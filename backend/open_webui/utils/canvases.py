"""Canvas edits and reads, shared by the canvas router and the model's canvas tools.

An edit is a list of operations on elements keyed by id. While anyone has the canvas open, the edit goes into
the live Yjs document as one more peer, so their work merges with it and they see it land; the stored canvas is
saved either way, and the caller gets back what was applied.
"""

import hashlib
import json
import math
import re
import time
import uuid

import pycrdt as Y
from open_webui.models.canvases import CANVAS_MAPS, Canvases, CanvasModel, normalize_canvas_data

# A point is an arrow's free end: a place on the canvas, not a box.
NODE_TYPES = ('text', 'group', 'drawing', 'line', 'ref', 'point')
SHAPES = (
    'rectangle',
    'ellipse',
    'pill',
    'diamond',
    'hexagon',
    'parallelogram',
    'cylinder',
    'speech',
    'cloud',
    'person',
    'sticky',
    'lifeline',
    'none',
)
# The JSON Canvas preset colors: red, orange, yellow, green, cyan, purple.
COLORS = ('1', '2', '3', '4', '5', '6')
SIDES = ('top', 'right', 'bottom', 'left')
ENDS = ('none', 'arrow')
REF_TYPES = ('task', 'note', 'chat', 'user')

NODE_FIELDS = {
    'type': str,
    'x': (int, float),
    'y': (int, float),
    'width': (int, float),
    'height': (int, float),
    'color': str,
    'text': str,
    'label': str,
    'shape': str,
    'ref': dict,
    'points': list,
    'tool': str,
    'dashed': bool,
    'toEnd': str,
    'layout': dict,
}
EDGE_FIELDS = {
    'fromNode': str,
    'toNode': str,
    'fromSide': str,
    'toSide': str,
    'fromEnd': str,
    'toEnd': str,
    'color': str,
    'label': str,
    'dashed': bool,
    'order': int,
    # Where the elbow's middle segment sits, as a share of the way from start to end; 0.5 when left out.
    'bend': (int, float),
    # The path the browser's layout found around other boxes; it holds while both boxes stay where they were.
    'route': dict,
}
# Who and when ride on every element; they are not part of what it looks like.
STAMP_FIELDS = ('updated_by', 'updated_at')


class CanvasOperationError(ValueError):
    pass


def _check_value(field: str, value, allowed: tuple, kind: str):
    if value is not None and value not in allowed:
        raise CanvasOperationError(f'{kind} {field} must be one of: {", ".join(allowed)}')


def _clean(element: dict, fields: dict, kind: str) -> dict:
    cleaned = {}
    for field, value in element.items():
        if field in ('id', *STAMP_FIELDS):
            continue
        if field not in fields:
            raise CanvasOperationError(f'Unknown {kind} field "{field}"')
        if value is None:
            continue
        expected = fields[field]
        if isinstance(value, bool) and expected is not bool:
            raise CanvasOperationError(f'{kind} {field} has the wrong type')
        if not isinstance(value, expected):
            raise CanvasOperationError(f'{kind} {field} has the wrong type')
        cleaned[field] = value
    return cleaned


def _clean_node(node: dict) -> dict:
    node = _clean(node, NODE_FIELDS, 'Node')
    node.setdefault('type', 'text')
    # Models write HTML line breaks into box text; a canvas box breaks lines on newlines.
    for field in ('text', 'label'):
        if field in node:
            node[field] = re.sub(r'<br\s*/?>', '\n', node[field], flags=re.IGNORECASE)
    _check_value('type', node['type'], NODE_TYPES, 'Node')
    _check_value('shape', node.get('shape'), SHAPES, 'Node')
    _check_value('color', node.get('color'), COLORS, 'Node')
    _check_value('toEnd', node.get('toEnd'), ENDS, 'Node')
    _check_value('tool', node.get('tool'), ('pen', 'highlighter'), 'Node')
    if node['type'] == 'ref':
        ref = node.get('ref') or {}
        _check_value('ref.type', ref.get('type'), REF_TYPES, 'Node')
        if not isinstance(ref.get('id'), str) or not ref['id']:
            raise CanvasOperationError('A ref node needs ref: {"type": ..., "id": ...}')
        node['ref'] = {'type': ref['type'], 'id': ref['id']}
    if node['type'] in ('drawing', 'line'):
        points = node.get('points') or []
        if len(points) < 2 or not all(
            isinstance(p, list) and len(p) == 2 and all(isinstance(c, (int, float)) for c in p) for p in points
        ):
            raise CanvasOperationError('Drawings and lines need points: [[x, y], ...] relative to x, y')
    if ('x' in node) != ('y' in node):
        raise CanvasOperationError('Give both x and y, or neither to have the node laid out')
    if node['type'] == 'point' and 'x' not in node:
        raise CanvasOperationError('A point is a free arrow end and needs x and y')
    return node


def _clean_edge(edge: dict, nodes: dict) -> dict:
    edge = _clean(edge, EDGE_FIELDS, 'Edge')
    for end in ('fromNode', 'toNode'):
        if edge.get(end) not in nodes:
            raise CanvasOperationError(f'Edge {end} "{edge.get(end)}" is not a node on this canvas')
    for side in ('fromSide', 'toSide'):
        _check_value(side, edge.get(side), SIDES, 'Edge')
    for end in ('fromEnd', 'toEnd'):
        _check_value(end, edge.get(end), ENDS, 'Edge')
    _check_value('color', edge.get('color'), COLORS, 'Edge')
    return edge


def _new_id(taken) -> str:
    while (id := uuid.uuid4().hex[:8]) in taken:
        pass
    return id


def apply_operations(data: dict, operations: list[dict], user_id: str) -> tuple[dict, list[dict]]:
    """Apply every operation or none: the new canvas data and, per operation, what it did."""
    data = normalize_canvas_data(data)
    nodes, edges = dict(data['nodes']), dict(data['edges'])
    stamp = {'updated_by': user_id, 'updated_at': int(time.time() * 1000)}
    applied = []

    # Nodes added without a place in one request are laid out together, as one diagram.
    added_batch = _new_id(())

    def add_node(node: dict) -> str:
        id = node.get('id') or _new_id(nodes.keys() | edges.keys())
        if not isinstance(id, str) or id in nodes or id in edges:
            raise CanvasOperationError(f'Id "{id}" is already used on this canvas')
        node = _clean_node(node)
        if needs_place(node) and 'layout' not in node:
            node['layout'] = {'batch': added_batch, 'direction': 'TB'}
        nodes[id] = {**node, **stamp}
        return id

    def add_edge(edge: dict) -> str:
        id = edge.get('id') or _new_id(nodes.keys() | edges.keys())
        if not isinstance(id, str) or id in nodes or id in edges:
            raise CanvasOperationError(f'Id "{id}" is already used on this canvas')
        edges[id] = {**_clean_edge(edge, nodes), **stamp}
        return id

    def remove(id: str):
        if id in nodes:
            del nodes[id]
            for edge_id in [edge_id for edge_id, edge in edges.items() if id in (edge['fromNode'], edge['toNode'])]:
                del edges[edge_id]
        elif id in edges:
            del edges[id]
        else:
            raise CanvasOperationError(f'"{id}" is not on this canvas')
        # A free end goes with the last arrow that used it.
        used = {end for edge in edges.values() for end in (edge['fromNode'], edge['toNode'])}
        for point_id in [id for id, node in nodes.items() if node.get('type') == 'point' and id not in used]:
            del nodes[point_id]

    def relayout(ids: list[str] | None, direction: str | None) -> list[str]:
        """Lay nodes out again as one diagram: boxes, refs and groups, or the ones named."""
        _check_value('direction', direction, ('TB', 'LR'), 'Layout')
        movable = [
            id
            for id, node in nodes.items()
            if node.get('type') in ('text', 'ref', 'group') and node.get('shape') != 'lifeline'
        ]
        ids = ids or movable
        for id in ids:
            if id not in movable:
                raise CanvasOperationError(f'"{id}" is not a box or group that can be laid out')
        batch = _new_id(())
        # A group keeps what is inside it now as its members, so it wraps them again where they land.
        boxes = {id: _box(nodes[id]) for id in ids}
        laid_out = {}
        for id in ids:
            node = nodes[id]
            layout = {'batch': batch, 'direction': direction or 'TB'}
            if node.get('type') == 'group' and boxes[id]:
                outer = boxes[id]
                layout['members'] = [
                    other
                    for other in ids
                    if other != id
                    and boxes[other]
                    and nodes[other].get('type') != 'group'
                    and outer[0] <= boxes[other][0]
                    and outer[1] <= boxes[other][1]
                    and boxes[other][2] <= outer[2]
                    and boxes[other][3] <= outer[3]
                ]
            # Boxes keep their measured size; a group's comes from what it wraps.
            dropped = ('x', 'y', 'width', 'height') if node.get('type') == 'group' else ('x', 'y')
            laid_out[id] = {**{k: v for k, v in node.items() if k not in dropped}, 'layout': layout, **stamp}
        nodes.update(laid_out)
        return ids

    for index, operation in enumerate(operations):
        try:
            if not isinstance(operation, dict):
                raise CanvasOperationError('Each operation is an object with an action')
            action = operation.get('action')
            if action == 'add_node':
                applied.append({'action': action, 'id': add_node(operation.get('node') or {})})
            elif action == 'add_edge':
                applied.append({'action': action, 'id': add_edge(operation.get('edge') or {})})
            elif action == 'update':
                id, changes = operation.get('id'), operation.get('changes') or {}
                if id in nodes:
                    nodes[id] = {**_clean_node({**nodes[id], **changes}), **stamp}
                elif id in edges:
                    edges[id] = {**_clean_edge({**edges[id], **changes}, nodes), **stamp}
                else:
                    raise CanvasOperationError(f'"{id}" is not on this canvas')
                applied.append({'action': action, 'id': id})
            elif action == 'remove':
                ids = operation.get('ids') or []
                for id in ids:
                    remove(id)
                applied.append({'action': action, 'ids': ids})
            elif action == 'clear':
                nodes.clear()
                edges.clear()
                applied.append({'action': action})
            elif action == 'mermaid':
                created = {}
                batch = _new_id(())
                for item in parse_mermaid(operation.get('source') or '', batch):
                    if 'node' in item:
                        mermaid_id = item['node'].pop('id')
                        node_id = mermaid_id if mermaid_id not in nodes and mermaid_id not in edges else None
                        members = item['node'].get('layout', {}).get('members')
                        if members:
                            item['node']['layout']['members'] = [created[member] for member in members]
                        created[mermaid_id] = add_node({**item['node'], 'id': node_id})
                    else:
                        edge = item['edge']
                        add_edge({**edge, 'fromNode': created[edge['fromNode']], 'toNode': created[edge['toNode']]})
                applied.append({'action': action, 'ids': created})
            elif action == 'layout':
                applied.append({'action': action, 'ids': relayout(operation.get('ids'), operation.get('direction'))})
            else:
                raise CanvasOperationError(
                    'action must be add_node, add_edge, update, remove, clear, mermaid or layout'
                )
        except CanvasOperationError as e:
            raise CanvasOperationError(f'Operation {index}: {e}') from None

    place_unplaced(nodes, edges)
    return {**data, 'nodes': nodes, 'edges': edges}, applied


# Layout
#
# The same layout the browser runs (layoutNodes in src/lib/components/canvas/elements.ts), so nodes a model adds
# have places as soon as they are saved. The server can't measure text, so it sizes boxes at their smallest, as the
# CSS draws them; nodes keep their layout marker, and the browser lays them out again with measured sizes.

# Keep in step with SEQUENCE_ROW and placedSize in elements.ts.
SEQUENCE_ROW = 40
SMALLEST = {'sticky': (96, 96)}
SMALLEST_BOX = (64, 36)


def _rank(ids: list[str], edges: dict) -> dict[str, int]:
    """Longest path from the sources, so arrows point down the ranks; edges back up a cycle are skipped."""
    in_batch = set(ids)
    out: dict[str, list[str]] = {}
    for edge in edges.values():
        if edge['fromNode'] in in_batch and edge['toNode'] in in_batch and edge['fromNode'] != edge['toNode']:
            out.setdefault(edge['fromNode'], []).append(edge['toNode'])
    state: dict[str, str] = {}
    order: list[str] = []

    def visit(id: str):
        if id in state:
            return
        state[id] = 'visiting'
        for next in out.get(id, []):
            if state.get(next) != 'visiting':
                visit(next)
        state[id] = 'done'
        order.append(id)

    for id in ids:
        visit(id)
    position = {id: index for index, id in enumerate(order)}
    rank: dict[str, int] = {}
    for id in reversed(order):
        rank.setdefault(id, 0)
        for next in out.get(id, []):
            if position[next] < position[id]:
                rank[next] = max(rank.get(next, 0), rank[id] + 1)
    return rank


def needs_place(node: dict) -> bool:
    """A box, ref or group with no position yet; ink and free arrow ends always have one."""
    return node.get('type') in ('text', 'ref', 'group') and node.get('x') is None


def place_unplaced(nodes: dict, edges: dict) -> None:
    """Give every node still waiting for a place one, beside what is already placed."""
    # A box someone added without a place, before boxes were marked for layout, is laid out too.
    for id, node in nodes.items():
        if needs_place(node) and 'layout' not in node:
            nodes[id] = {**node, 'layout': {'batch': 'unplaced', 'direction': 'TB'}}
    pending = [(id, node) for id, node in nodes.items() if node.get('layout') and node.get('x') is None]
    if not pending:
        return
    sizes = {
        id: (
            node.get('width') or SMALLEST.get(node.get('shape'), SMALLEST_BOX)[0],
            node.get('height') or SMALLEST.get(node.get('shape'), SMALLEST_BOX)[1],
        )
        for id, node in pending
    }
    placed = [node for node in nodes.values() if node.get('x') is not None and node.get('y') is not None]
    right = max((node['x'] + (node.get('width') or 0) for node in placed), default=0)
    top = min((node['y'] for node in placed), default=0)
    origin_x = right

    batches: dict[str, list] = {}
    for id, node in pending:
        batches.setdefault(node['layout']['batch'], []).append((id, node))

    for batch in batches.values():
        members = [(id, node) for id, node in batch if node.get('type') != 'group']
        if not members:
            continue
        # The tallest node plus a row for an arrow's label, as the browser spaces them.
        gap = max(sizes[id][1] for id, _ in members) + SEQUENCE_ROW
        origin_x += gap if placed or origin_x > right else 0
        boxes: dict[str, tuple] = {}

        if any(node['layout'].get('sequence') for _, node in members):
            width = max(sizes[id][0] for id, _ in members)
            x = origin_x
            for id, node in sorted(members, key=lambda item: item[1]['layout'].get('order', 0)):
                boxes[id] = (x, top, width, SEQUENCE_ROW * (node['layout'].get('messages', 0) + 2))
                x += width + gap
        else:
            across_first = members[0][1]['layout'].get('direction', 'TB') == 'TB'
            ids = [id for id, _ in members]
            rank = _rank(ids, edges)
            ranks: dict[int, list[str]] = {}
            for id in ids:
                ranks.setdefault(rank[id], []).append(id)

            def across(id):
                return sizes[id][0] if across_first else sizes[id][1]

            def along(id):
                return sizes[id][1] if across_first else sizes[id][0]

            def row_width(row):
                return sum(across(id) for id in row) + gap * (len(row) - 1)

            widest = max(row_width(row) for row in ranks.values())
            offset = 0
            for level in sorted(ranks):
                row = ranks[level]
                cursor = (widest - row_width(row)) / 2
                depth = max(along(id) for id in row)
                for id in row:
                    a, b = cursor, offset + (depth - along(id)) / 2
                    boxes[id] = (
                        origin_x + (a if across_first else b),
                        top + (b if across_first else a),
                        *sizes[id],
                    )
                    cursor += across(id) + gap
                offset += depth + gap

        for id, (x, y, width, height) in boxes.items():
            nodes[id] = {**nodes[id], 'x': round(x), 'y': round(y), 'width': round(width), 'height': round(height)}

        # A group wraps its members, with its title above them.
        for id, node in batch:
            if node.get('type') != 'group':
                continue
            inside = [boxes[member] for member in node['layout'].get('members', []) if member in boxes]
            if not inside:
                nodes[id] = {**node, 'x': round(origin_x), 'y': round(top), 'width': gap * 4, 'height': gap * 2}
                continue
            pad = gap / 2
            x = min(box[0] for box in inside) - pad
            y = min(box[1] for box in inside) - pad - gap / 2
            nodes[id] = {
                **node,
                'x': round(x),
                'y': round(y),
                'width': round(max(box[0] + box[2] for box in inside) + pad - x),
                'height': round(max(box[1] + box[3] for box in inside) + pad - y),
            }

        origin_x = max([origin_x] + [node['x'] + node['width'] for id, node in nodes.items() if id in dict(batch)])


# Mermaid


MERMAID_SKIP = re.compile(r'^(%%|classDef\b|class\b|style\b|linkStyle\b|click\b|direction\b)')
MERMAID_ID = r'[A-Za-z0-9_]+(?:[.-](?![-.>=])[A-Za-z0-9_]+)*'
MERMAID_SHAPE = (
    r'\[\[.*?\]\]|\[\(.*?\)\]|\[/.*?/\]|\[\\.*?\\\]|\(\(\(.*?\)\)\)|\(\(.*?\)\)|\(\[.*?\]\)'
    r'|\[.*?\]|\(.*?\)|\{\{.*?\}\}|\{.*?\}|>.*?\]'
)
MERMAID_NODE = re.compile(rf'\s*({MERMAID_ID})\s*({MERMAID_SHAPE})?(?::::\w+)?\s*')
MERMAID_LINK = re.compile(r'\s*(<)?(-{2,}|={2,}|-\.+-)(>|x|o)?\s*(?:\|([^|]*)\|)?\s*')
# "A -- text --> B" is "A -->|text| B" written another way.
MERMAID_LINK_TEXT = re.compile(r'(--|==|-\.)\s+([^-=.>|\s][^>|]*?)\s+(-{2,}>?|={2,}>?|\.-+>?)')
MERMAID_MESSAGE = re.compile(r'^(.+?)\s*(--?>>|--?>|--?x|--?\))\s*[+-]?\s*(.+?)\s*:\s*(.*)$')
MERMAID_PARTICIPANT = re.compile(r'^(?:participant|actor)\s+(\S+)(?:\s+as\s+(.+))?$')


def _mermaid_text(text: str) -> str:
    text = text.strip()
    if len(text) >= 2 and text[0] == text[-1] == '"':
        text = text[1:-1]
    return re.sub(r'<br\s*/?>', '\n', text).strip()


def _mermaid_shape(shape: str) -> tuple[str, str]:
    """A Mermaid shape's text, and the canvas shape closest to it."""
    for opening, closing, canvas_shape in (
        ('(((', ')))', 'ellipse'),
        ('((', '))', 'ellipse'),
        ('([', '])', 'pill'),
        ('{{', '}}', 'hexagon'),
        ('[[', ']]', 'rectangle'),
        ('[(', ')]', 'cylinder'),
        ('[/', '/]', 'parallelogram'),
        ('[\\', '\\]', 'parallelogram'),
        ('{', '}', 'diamond'),
        ('(', ')', 'rectangle'),
        ('[', ']', 'rectangle'),
        ('>', ']', 'rectangle'),
    ):
        if shape.startswith(opening) and shape.endswith(closing):
            return _mermaid_text(shape[len(opening) : -len(closing)]), canvas_shape
    return _mermaid_text(shape), 'rectangle'


def parse_mermaid(source: str, batch: str) -> list[dict]:
    """A flowchart or sequence diagram as nodes and edges, without positions: the canvas lays them out."""
    lines = [line.strip() for line in source.strip().splitlines()]
    lines = [line for line in lines if line and not line.startswith('%%')]
    if not lines:
        raise CanvasOperationError('Mermaid source is empty')
    header = lines[0].split()
    if header[0] == 'sequenceDiagram':
        return _parse_sequence(lines[1:], batch)
    if header[0] not in ('flowchart', 'graph'):
        raise CanvasOperationError('Only Mermaid flowchart (graph) and sequenceDiagram are supported')
    direction = 'LR' if len(header) > 1 and header[1] in ('LR', 'RL') else 'TB'
    return _parse_flowchart(lines[1:], batch, direction)


def _parse_flowchart(lines: list[str], batch: str, direction: str) -> list[dict]:
    nodes: dict[str, dict] = {}
    edges: list[dict] = []
    groups: list[dict] = []
    stack: list[dict] = []
    layout = {'batch': batch, 'direction': direction}

    def node(id: str, shape: str | None):
        if id not in nodes:
            nodes[id] = {'id': id, 'type': 'text', 'text': id, 'shape': 'rectangle', 'layout': layout}
        if shape:
            nodes[id]['text'], nodes[id]['shape'] = _mermaid_shape(shape)
        for group in stack:
            if id not in group['members']:
                group['members'].append(id)

    def group_of(statement: str, at: int) -> tuple[list[str], int]:
        ids = []
        while True:
            match = MERMAID_NODE.match(statement, at)
            if not match:
                raise CanvasOperationError(f'Mermaid: cannot read "{statement}"')
            node(match.group(1), match.group(2))
            ids.append(match.group(1))
            at = match.end()
            if not statement.startswith('&', at):
                return ids, at
            at += 1

    for line in lines:
        for statement in line.rstrip(';').split(';'):
            statement = statement.strip()
            if not statement or MERMAID_SKIP.match(statement):
                continue
            if statement.startswith('subgraph'):
                rest = statement[len('subgraph') :].strip()
                match = re.match(rf'({MERMAID_ID})\s*(\[.*\])?$', rest)
                if match:
                    id = match.group(1)
                    title = _mermaid_shape(match.group(2))[0] if match.group(2) else id
                else:
                    id, title = f'group{len(groups)}', _mermaid_text(rest)
                group = {'id': id, 'label': title, 'members': []}
                groups.append(group)
                stack.append(group)
                continue
            if statement == 'end':
                if stack:
                    stack.pop()
                continue
            statement = MERMAID_LINK_TEXT.sub(_link_with_text, statement)
            sources, at = group_of(statement, 0)
            while at < len(statement):
                link = MERMAID_LINK.match(statement, at)
                if not link:
                    raise CanvasOperationError(f'Mermaid: cannot read "{statement}"')
                targets, at = group_of(statement, link.end())
                for source in sources:
                    for target in targets:
                        edge = {'fromNode': source, 'toNode': target}
                        if link.group(1):
                            edge['fromEnd'] = 'arrow'
                        edge['toEnd'] = 'arrow' if link.group(3) else 'none'
                        if link.group(2).startswith('-.'):
                            edge['dashed'] = True
                        if link.group(4):
                            edge['label'] = _mermaid_text(link.group(4))
                        edges.append(edge)
                sources = targets

    items = [
        {
            'node': {
                'id': group['id'],
                'type': 'group',
                'label': group['label'],
                'layout': {**layout, 'members': group['members']},
            }
        }
        for group in groups
        if group['id'] not in nodes
    ]
    # Groups come after their members, so their member ids are known when they are added.
    return [{'node': node} for node in nodes.values()] + items + [{'edge': edge} for edge in edges]


def _link_with_text(match: re.Match) -> str:
    opening, text, closing = match.group(1), match.group(2), match.group(3)
    head = '>' if closing.endswith('>') else ''
    body = {'--': '--', '==': '==', '-.': '-.-'}[opening]
    return f'{body}{head}|{text}| '


def _parse_sequence(lines: list[str], batch: str) -> list[dict]:
    participants: dict[str, dict] = {}
    messages: list[dict] = []

    def participant(id: str, name: str | None = None):
        if id not in participants:
            participants[id] = {
                'id': id,
                'type': 'text',
                'shape': 'lifeline',
                'text': id,
                'layout': {'batch': batch, 'sequence': True, 'order': len(participants)},
            }
        if name:
            participants[id]['text'] = _mermaid_text(name)

    for line in lines:
        if match := MERMAID_PARTICIPANT.match(line):
            participant(match.group(1), match.group(2))
        elif match := MERMAID_MESSAGE.match(line):
            source, arrow, target, text = match.groups()
            participant(source)
            participant(target)
            message = {
                'fromNode': source,
                'toNode': target,
                'order': len(messages),
                'toEnd': 'arrow' if '>' in arrow or ')' in arrow else 'none',
            }
            if arrow.startswith('--'):
                message['dashed'] = True
            if text.strip():
                message['label'] = _mermaid_text(text)
            messages.append(message)
    if not participants:
        raise CanvasOperationError('Mermaid: the sequence diagram has no participants')
    for node in participants.values():
        node['layout']['messages'] = len(messages)
    return [{'node': node} for node in participants.values()] + [{'edge': message} for message in messages]


# Live document


async def read_canvas_data(canvas: CanvasModel) -> dict:
    """The canvas as people see it now: the live document while it is open, else the stored one."""
    from open_webui.socket.main import YDOC_MANAGER

    document_id = f'canvas:{canvas.id}'
    updates = await YDOC_MANAGER.get_updates(document_id) if await YDOC_MANAGER.document_exists(document_id) else []
    if not updates:
        return normalize_canvas_data(canvas.data)
    doc = Y.Doc()
    for update in updates:
        doc.apply_update(bytes(update))
    return normalize_canvas_data({key: doc.get(key, type=Y.Map).to_py() for key in CANVAS_MAPS})


async def write_canvas(canvas_id: str, operations: list[dict], user_id: str) -> tuple[CanvasModel, list[dict]]:
    from open_webui.socket.main import YDOC_MANAGER, sio

    document_id = f'canvas:{canvas_id}'
    async with YDOC_MANAGER.lock(document_id):
        canvas = await Canvases.get_canvas_by_id(canvas_id)
        if not canvas:
            raise CanvasOperationError('Canvas not found')
        if not await YDOC_MANAGER.document_exists(document_id):
            data, applied = apply_operations(canvas.data, operations, user_id)
            return await Canvases.update_canvas_by_id(canvas_id, data=data), applied

        # Someone has it open: change the live document as a peer, so their edits and ours both land.
        doc = Y.Doc()
        updates = await YDOC_MANAGER.get_updates(document_id)
        for update in updates:
            doc.apply_update(bytes(update))
        maps = {key: doc.get(key, type=Y.Map) for key in CANVAS_MAPS}
        base = {key: maps[key].to_py() for key in CANVAS_MAPS} if updates else canvas.data
        data, applied = apply_operations(base, operations, user_id)

        state = doc.get_state()
        with doc.transaction():
            for key in ('nodes', 'edges'):
                live = maps[key]
                for id in [id for id in live.keys() if id not in data[key]]:
                    del live[id]
                for id, element in data[key].items():
                    if live.get(id) != element:
                        live[id] = element
            if not updates:
                for id, selection in data['selection'].items():
                    maps['selection'][id] = selection
        update = list(doc.get_update(state))
        if not await YDOC_MANAGER.append_to_updates(document_id=document_id, update=update):
            raise CanvasOperationError('The canvas is too large to change')
        await sio.emit(
            'ydoc:document:update',
            {'document_id': document_id, 'user_id': user_id, 'update': update, 'socket_id': None},
            room=f'doc_{document_id}',
        )
        return await Canvases.update_canvas_by_id(canvas_id, data=data), applied


# Reading a canvas


def _fingerprint(element: dict) -> dict:
    """What an element looks like, without who changed it; long point lists become a hash."""
    # A route is the layout's, not anyone's edit, and is redrawn whenever boxes move.
    shown = {key: value for key, value in element.items() if key not in (*STAMP_FIELDS, 'route')}
    if 'points' in shown:
        shown['points'] = hashlib.sha1(json.dumps(shown['points']).encode()).hexdigest()[:12]
    return shown


def _box(node: dict) -> tuple[float, float, float, float] | None:
    if not all(isinstance(node.get(key), (int, float)) for key in ('x', 'y', 'width', 'height')):
        return None
    return node['x'], node['y'], node['x'] + node['width'], node['y'] + node['height']


def _inside(point: tuple[float, float], box) -> bool:
    return box[0] <= point[0] <= box[2] and box[1] <= point[1] <= box[3]


def describe_ink(node: dict, nodes: dict) -> str:
    """Where a stroke or line sits, by the elements it touches: plain geometry, no tuned distances."""
    points = node.get('points') or []
    if not points or not isinstance(node.get('x'), (int, float)):
        return 'not placed yet'
    absolute = [(node['x'] + px, node['y'] + py) for px, py in points]
    boxes = {
        id: box for id, other in nodes.items() if other.get('type') not in ('drawing', 'line') and (box := _box(other))
    }

    def name(id):
        text = nodes[id].get('text') or nodes[id].get('label')
        return f'`{id}`' + (f' ("{text[:40]}")' if text else '')

    start = next(
        (id for id, box in boxes.items() if _inside(absolute[0], box) and nodes[id].get('type') != 'group'), None
    )
    end = next(
        (id for id, box in boxes.items() if _inside(absolute[-1], box) and nodes[id].get('type') != 'group'), None
    )
    if start and end and start != end:
        return f'from {name(start)} to {name(end)}'
    xs, ys = [p[0] for p in absolute], [p[1] for p in absolute]
    bounds = (min(xs), min(ys), max(xs), max(ys))
    over = [
        id
        for id, box in boxes.items()
        if box[0] <= bounds[2] and bounds[0] <= box[2] and box[1] <= bounds[3] and bounds[1] <= box[3]
    ]
    if over:
        return 'over ' + ', '.join(name(id) for id in over)
    if not boxes:
        return 'on an empty canvas'
    center = ((bounds[0] + bounds[2]) / 2, (bounds[1] + bounds[3]) / 2)
    nearest = min(
        boxes,
        key=lambda id: math.dist(center, ((boxes[id][0] + boxes[id][2]) / 2, (boxes[id][1] + boxes[id][3]) / 2)),
    )
    return f'in empty space; the nearest element is {name(nearest)}'


async def resolve_refs(nodes: dict, user) -> dict:
    """Each ref node's live state, as far as this user may see it."""
    from open_webui.models.chats import Chats
    from open_webui.models.folders import Folders
    from open_webui.models.notes import Notes
    from open_webui.models.tasks import Tasks, task_statuses
    from open_webui.models.users import Users
    from open_webui.utils.access_control.notes import has_note_access
    from open_webui.utils.access_control.tasks import has_task_access

    is_admin = user.role == 'admin'
    states = {}
    for id, node in nodes.items():
        ref = node.get('ref') if node.get('type') == 'ref' else None
        if not ref:
            continue
        state = None
        if ref['type'] == 'task':
            task = await Tasks.get_task_by_id(ref['id'])
            if task and (is_admin or await has_task_access(user.id, task, 'read')):
                folder = await Folders.get_folder_by_id(task.folder_id)
                status = next(
                    (s for s in task_statuses(folder.meta if folder else None) if s.get('id') == task.status), None
                )
                assignee = await Users.get_user_by_id(task.assignee_id) if task.assignee_id else None
                state = {
                    'title': task.title,
                    'number': task.number,
                    'status': (status or {}).get('name', task.status),
                    'assignee': assignee.name if assignee else None,
                    'href': f'/tasks/{task.id}',
                }
        elif ref['type'] == 'note':
            note = await Notes.get_note_by_id(ref['id'])
            if note and (is_admin or await has_note_access(user.id, note, 'read')):
                state = {'title': note.title, 'href': f'/notes/{note.id}'}
        elif ref['type'] == 'chat':
            chat = await Chats.get_chat_by_id_and_user_id(ref['id'], user.id)
            if chat:
                state = {'title': chat.title, 'href': f'/c/{chat.id}'}
        elif ref['type'] == 'user':
            other = await Users.get_user_by_id(ref['id'])
            if other:
                state = {'title': other.name}
        states[id] = state or {'unavailable': True}
    return states


async def canvas_comments(canvas_id: str, nodes: dict) -> list[dict]:
    """The canvas's comment threads, oldest first, each with the node or the spot it is pinned to."""
    from open_webui.internal.db import get_async_db_context
    from open_webui.models.comments import Comment
    from open_webui.models.config import Config
    from open_webui.models.users import User
    from open_webui.utils.channels import replace_mentions
    from sqlalchemy import select

    if not await Config.get('comments.enable'):
        return []
    async with get_async_db_context() as db:
        rows = (
            await db.execute(
                select(Comment, User.name)
                .outerjoin(User, User.id == Comment.user_id)
                .where(
                    Comment.resource_type == 'canvas', Comment.resource_id == canvas_id, Comment.deleted_at.is_(None)
                )
                .order_by(Comment.created_at, Comment.id)
            )
        ).all()
    threads = {}
    for comment, name in rows:
        shown = {'by': name, 'text': replace_mentions(comment.content)}
        if comment.parent_id:
            # Replies outlive a deleted first comment.
            threads.setdefault(comment.parent_id, {}).setdefault('replies', []).append(shown)
            continue
        if comment.target_id in nodes:
            shown['node'] = comment.target_id
        elif not comment.target_id and (position := (comment.meta or {}).get('position')):
            shown['at'] = position
        threads[comment.id] = shown
    return list(threads.values())


async def view_canvas(canvas: CanvasModel, user, view_key: str) -> dict:
    """The canvas for a model: its elements, what changed since this view last looked, and the user's selection."""
    from open_webui.models.users import Users

    data = await read_canvas_data(canvas)
    nodes, edges = data['nodes'], data['edges']
    refs = await resolve_refs(nodes, user)

    def shown_node(id, node):
        if node.get('type') in ('drawing', 'line'):
            shown = {'id': id, 'type': node['type'], 'description': describe_ink(node, nodes)}
            for key in ('tool', 'color', 'dashed', 'toEnd'):
                if key in node:
                    shown[key] = node[key]
            return shown
        shown = {'id': id, **{k: v for k, v in node.items() if k not in (*STAMP_FIELDS, 'layout')}}
        if id in refs:
            shown['state'] = refs[id]
        if 'layout' in node:
            # Placed by the server at the smallest box sizes; the canvas refines it once opened.
            shown['laid_out'] = 'roughly'
        return shown

    elements = {**nodes, **edges}
    views = (canvas.meta or {}).get('views') or {}
    previous = views.get(view_key)
    changes = None
    if previous is not None:
        seen = previous.get('elements') or {}
        names = {}

        async def who(element):
            user_id = element.get('updated_by')
            if user_id not in names:
                other = await Users.get_user_by_id(user_id) if user_id else None
                names[user_id] = other.name if other else None
            return names[user_id]

        changes = []
        for id, element in elements.items():
            now = _fingerprint(element)
            if id not in seen:
                changes.append({'change': 'added', 'id': id, 'by': await who(element)})
            elif seen[id] != now:
                # The canvas placing a node and measuring its text are not anyone's edit.
                automatic = {'layout', 'points'}
                if element.get('type') not in ('group', 'drawing', 'line'):
                    automatic |= {'width', 'height'}
                if seen[id].get('x') is None:
                    automatic |= {'x', 'y'}
                fields = {
                    key: {'was': seen[id].get(key), 'now': now.get(key)}
                    for key in seen[id].keys() | now.keys()
                    if seen[id].get(key) != now.get(key) and key not in automatic
                }
                redrawn = seen[id].get('points') != now.get('points')
                if not fields and not redrawn:
                    continue
                change = {'change': 'changed', 'id': id, 'by': await who(element), 'fields': fields}
                if redrawn:
                    change['redrawn'] = True
                changes.append(change)
        changes += [{'change': 'removed', 'id': id, 'was': seen[id]} for id in seen if id not in elements]

    await Canvases.update_canvas_by_id(
        canvas.id,
        meta={
            'views': {
                **views,
                view_key: {
                    'at': int(time.time() * 1000),
                    'elements': {id: _fingerprint(element) for id, element in elements.items()},
                },
            }
        },
    )

    selection = (data['selection'].get(user.id) or {}).get('ids') or []
    return {
        'id': canvas.id,
        'title': canvas.title,
        'nodes': [shown_node(id, node) for id, node in nodes.items()],
        'edges': [
            {'id': id, **{k: v for k, v in edge.items() if k not in (*STAMP_FIELDS, 'route')}}
            for id, edge in edges.items()
        ],
        'changes_since_last_view': changes if changes is not None else 'first view in this chat',
        'selection': [id for id in selection if id in elements],
        'comments': await canvas_comments(canvas.id, nodes),
    }
