"""Canvas edits and reads, shared by the canvas router and the model's canvas tools.

An edit is a list of operations on elements keyed by id. While anyone has the canvas open, the edit goes into
the live Yjs document as one more peer, so their work merges with it and they see it land; the stored canvas is
saved either way, and the caller gets back what was applied.
"""

import asyncio
import base64
import hashlib
import html.entities
import io
import json
import math
import mimetypes
import ntpath
import re
import time
import uuid
from collections import ChainMap
from concurrent.futures import ThreadPoolExecutor

import pycrdt as Y
from open_webui.env import FRONTEND_BUILD_DIR
from open_webui.models.canvases import CANVAS_MAPS, Canvases, CanvasModel, normalize_canvas_data, strokes_of
from open_webui.tools.visualizations import MAX_HTML_BYTES
from open_webui.utils.validate import IMAGE_FORMATS
from PIL import Image, ImageDraw, ImageFont, ImageOps
from starlette.datastructures import Headers

# A point is an arrow's free end: a place on the canvas, not a box.
NODE_TYPES = ('text', 'group', 'drawing', 'line', 'ref', 'point', 'file', 'html')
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
# Any other color is a hex one, as JSON Canvas writes it.
HEX_COLOR = re.compile(r'#[0-9a-fA-F]{6}')
SIDES = ('top', 'right', 'bottom', 'left')
ENDS = ('none', 'arrow')
REF_TYPES = ('task', 'note', 'chat', 'user', 'artifact')
# What a live page takes up when nobody says. An artifact's is ARTIFACT_SIZE in elements.ts too.
HTML_SIZE = (480, 320)
ARTIFACT_SIZE = (640, 480)
MAX_FILE_BYTES = 50 * 1024 * 1024
# Drawn as they are; any other file is shown in a preview. Keep in step with elements.ts.
IMAGE_EXTENSIONS = ('.png', '.jpg', '.jpeg', '.webp', '.gif')
MAX_ELEMENTS = 5_000
MAX_GROUP_DEPTH = 20
OPERATIONS_BUDGET_SECONDS = 2
MAX_NAMED_ELEMENTS = 20
MAX_DESCRIPTIONS_LENGTH = 500_000

# Views and screenshots share two threads, so that they never take the ones the rest of the app needs.
CANVAS_EXECUTOR = ThreadPoolExecutor(max_workers=2, thread_name_prefix='canvas')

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
    # A drawing's strokes: lists of [x, y] or [x, y, pressure], relative to x, y.
    'strokes': list,
    'strokeWidth': (int, float),
    'tool': str,
    # The element a drawing marks, and that element's box when it was drawn: the drawing follows it.
    'on': dict,
    # The id of a file, or of an HTML node's page.
    'file': str,
    # The file's own name, which says how to preview it. An image has none: it is drawn as it is.
    'name': str,
    # Where on someone's machine the file came from: their canvas copies it again when it changes there.
    'source': dict,
    # The browser still has to fit the height of an HTML node to its page.
    'fit': bool,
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


def _check_color(value, kind: str):
    if value is not None and value not in COLORS and not HEX_COLOR.fullmatch(value):
        raise CanvasOperationError(f'{kind} color must be one of: {", ".join(COLORS)}, or a hex color like "#1e90ff"')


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
        # Yjs returns whole numbers as floats when reading a live document.
        if expected is int and isinstance(value, float) and value.is_integer():
            value = int(value)
        if not isinstance(value, expected):
            raise CanvasOperationError(f'{kind} {field} has the wrong type')
        cleaned[field] = value
    return cleaned


def file_size(name: str) -> tuple[int, int]:
    """The room a file's preview gets when nobody says. Keep in step with fileSize in elements.ts."""
    extension = ntpath.splitext(name)[1].lower()
    if extension in ('.mp3', '.wav', '.ogg', '.oga', '.flac', '.m4a', '.aac', '.wma', '.opus'):
        return 360, 96
    return (480, 620) if extension in ('.pdf', '.docx') else (480, 360)


def _clean_node(node: dict) -> dict:
    node = _clean(node, NODE_FIELDS, 'Node')
    node.setdefault('type', 'text')
    # Models write HTML line breaks into box text; a canvas box breaks lines on newlines.
    for field in ('text', 'label'):
        if field in node:
            node[field] = re.sub(r'<br\s*/?>', '\n', node[field], flags=re.IGNORECASE)
    _check_value('type', node['type'], NODE_TYPES, 'Node')
    _check_value('shape', node.get('shape'), SHAPES, 'Node')
    _check_color(node.get('color'), 'Node')
    _check_value('toEnd', node.get('toEnd'), ENDS, 'Node')
    _check_value('tool', node.get('tool'), ('pen', 'highlighter'), 'Node')
    if node['type'] == 'ref':
        ref = node.get('ref') or {}
        _check_value('ref.type', ref.get('type'), REF_TYPES, 'Node')
        if not isinstance(ref.get('id'), str) or not ref['id']:
            raise CanvasOperationError('A ref node needs ref: {"type": ..., "id": ...}')
        node['ref'] = {'type': ref['type'], 'id': ref['id']}
        if ref['type'] == 'artifact':
            node.setdefault('width', ARTIFACT_SIZE[0])
            node.setdefault('height', ARTIFACT_SIZE[1])
    if node['type'] in ('drawing', 'line'):
        strokes = strokes_of(node)
        if not strokes or not all(
            len(stroke) > 1
            and all(
                isinstance(p, list) and len(p) in (2, 3) and all(isinstance(c, (int, float)) for c in p) for p in stroke
            )
            for stroke in strokes
        ):
            raise CanvasOperationError('Drawings and lines need strokes: [[[x, y], ...], ...] relative to x, y')
        if 'x' not in node or 'y' not in node:
            raise CanvasOperationError('A drawing needs x and y')
        if 'width' not in node or 'height' not in node:
            # The canvas scales a drawing by its size, so one that came without a size gets its own.
            x, y = node['x'], node['y']
            node.pop('points', None)
            node.update(_ink([[[x + p[0], y + p[1], *p[2:]] for p in stroke] for stroke in strokes]))
    if node['type'] == 'file':
        if node.get('file') and node.get('name'):
            width, height = file_size(node['name'])
            node.setdefault('width', width)
            node.setdefault('height', height)
        if not (node.get('file') and node.get('width') and node.get('height')):
            raise CanvasOperationError('A file node needs file: the URL or machine path of a file')
    if node['type'] == 'html':
        if not node.get('file'):
            raise CanvasOperationError('An HTML node needs html: the page to show')
        node.setdefault('width', HTML_SIZE[0])
        if not node.get('height'):
            node.update(height=HTML_SIZE[1], fit=True)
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
    _check_color(edge.get('color'), 'Edge')
    return edge


# Drawing


def _curve(*control: tuple[float, float]) -> list[tuple[float, float]]:
    """A Bézier curve with these control points, as short straight steps."""
    line = []
    for step in range(25):
        points = control
        while len(points) > 1:
            points = [
                (ax + (bx - ax) * step / 24, ay + (by - ay) * step / 24)
                for (ax, ay), (bx, by) in zip(points, points[1:])
            ]
        line.append(points[0])
    return line


def _elliptical_arc(
    start: tuple, rx: float, ry: float, rotation: float, large: float, sweep: float, end: tuple
) -> list[tuple[float, float]]:
    """An SVG arc, as short straight steps: the endpoint to center conversion of the SVG spec (B.2.4)."""
    rx, ry = abs(rx), abs(ry)
    if not rx or not ry or start == end:
        return _curve(start, end)
    cos, sin = math.cos(math.radians(rotation)), math.sin(math.radians(rotation))
    dx, dy = (start[0] - end[0]) / 2, (start[1] - end[1]) / 2
    x, y = cos * dx + sin * dy, cos * dy - sin * dx
    # Radii too small to reach grow until they do.
    grow = max(1, math.hypot(x / rx, y / ry))
    rx, ry = rx * grow, ry * grow
    offset = math.sqrt(max(0, (rx * ry) ** 2 / ((rx * y) ** 2 + (ry * x) ** 2) - 1))
    if bool(large) == bool(sweep):
        offset = -offset
    cx, cy = offset * rx * y / ry, -offset * ry * x / rx
    angle = math.atan2((y - cy) / ry, (x - cx) / rx)
    turn = math.atan2((-y - cy) / ry, (-x - cx) / rx) - angle
    if sweep and turn < 0:
        turn += 2 * math.pi
    elif not sweep and turn > 0:
        turn -= 2 * math.pi
    middle = (start[0] + end[0]) / 2, (start[1] + end[1]) / 2
    line = []
    for step in range(25):
        at = angle + turn * step / 24
        px, py = cx + rx * math.cos(at), cy + ry * math.sin(at)
        line.append((middle[0] + cos * px - sin * py, middle[1] + sin * px + cos * py))
    return line


PATH_TOKEN = re.compile(r'[\s,]*(?:([MLHVCSQTAZ])|([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?))', re.IGNORECASE)
PATH_ARGUMENTS = {'M': 2, 'L': 2, 'H': 1, 'V': 1, 'C': 6, 'S': 4, 'Q': 4, 'T': 2, 'A': 7, 'Z': 0}
MAX_PATH_LENGTH = 100_000
MAX_PATH_POINTS = 20_000


def path_strokes(path: str) -> list[list[tuple[float, float]]]:
    """SVG path data as strokes, one for each part the pen draws without lifting."""
    if len(path) > MAX_PATH_LENGTH:
        raise CanvasOperationError(f'A path is at most {MAX_PATH_LENGTH} characters')
    commands: list[tuple[str, list[float]]] = []
    at = 0
    path = path.rstrip()
    while at < len(path):
        token = PATH_TOKEN.match(path, at)
        if not token:
            raise CanvasOperationError(f'Cannot read the path at "{path[at : at + 20]}"')
        at = token.end()
        if token.group(1):
            commands.append((token.group(1), []))
        elif not commands:
            raise CanvasOperationError('A path starts with M')
        else:
            commands[-1][1].append(float(token.group(2)))
    if not commands or commands[0][0] not in 'Mm':
        raise CanvasOperationError('A path starts with M')

    strokes: list[list[tuple[float, float]]] = []
    drawn_points = 0
    x = y = 0.0
    start = (0.0, 0.0)
    # The last curve's kind and control point, which S and T carry on from.
    last, control = '', (0.0, 0.0)
    for letter, numbers in commands:
        command = letter.upper()
        count = PATH_ARGUMENTS[command]
        if (len(numbers) % count or not numbers) if count else numbers:
            raise CanvasOperationError(f'Path command {letter} has the wrong number of values')
        for index in range(0, len(numbers) or 1, count or 1):
            values = numbers[index : index + count]
            dx, dy = (x, y) if letter.islower() else (0.0, 0.0)
            here = (x, y)
            # More pairs after a move are lines.
            if command == 'M' and index == 0:
                x, y = start = (values[0] + dx, values[1] + dy)
                strokes.append([start])
                last = 'M'
                continue
            if last == 'Z':
                strokes.append([here])
            if command == 'Z':
                line = _curve(here, start)
            elif command == 'H':
                line = _curve(here, (values[0] + dx, y))
            elif command == 'V':
                line = _curve(here, (x, values[0] + dy))
            elif command == 'A':
                line = _elliptical_arc(here, *values[:5], (values[5] + dx, values[6] + dy))
            else:
                points = [(values[i] + dx, values[i + 1] + dy) for i in range(0, count, 2)]
                if command in 'ST':
                    carries_on = last in ('CS' if command == 'S' else 'QT')
                    points.insert(0, (2 * x - control[0], 2 * y - control[1]) if carries_on else here)
                if command in 'CSQT':
                    control = points[-2]
                line = _curve(here, *points)
            strokes[-1] += line[1:]
            drawn_points += len(line) - 1
            if drawn_points > MAX_PATH_POINTS:
                raise CanvasOperationError(f'A path draws at most {MAX_PATH_POINTS} points')
            x, y = line[-1]
            last = command
    strokes = [stroke for stroke in strokes if len(stroke) > 1]
    if not strokes:
        raise CanvasOperationError('The path draws nothing')
    return strokes


def _ring(box: tuple[float, float, float, float]) -> list[tuple[float, float]]:
    """A loop around a box, drawn as a hand does it: a little past a full turn, ending outside where it began."""
    x, y, width, height = box
    stroke = []
    for step in range(53):
        turn = step / 48
        angle = 2 * math.pi * turn - 3 * math.pi / 4
        # The ellipse through a box's corners is wider than the box by the square root of two.
        reach = (1 + turn / 12) / math.sqrt(2)
        stroke.append(
            (x + width / 2 + width * reach * math.cos(angle), y + height / 2 + height * reach * math.sin(angle))
        )
    return stroke


def _ink(strokes: list) -> dict:
    """Strokes in canvas coordinates, as a drawing's place and size and its strokes inside that."""
    points = [point for stroke in strokes for point in stroke]
    x, y = round(min(p[0] for p in points)), round(min(p[1] for p in points))
    return {
        'x': x,
        'y': y,
        'width': max(1, round(max(p[0] for p in points) - x)),
        'height': max(1, round(max(p[1] for p in points) - y)),
        'strokes': [[[round(p[0] - x, 1), round(p[1] - y, 1), *p[2:]] for p in stroke] for stroke in strokes],
    }


def _placed_box(node: dict) -> tuple[float, float, float, float]:
    """A node's x, y, width and height; one no browser has measured yet counts at its smallest."""
    smallest = SMALLEST.get(node.get('shape'), SMALLEST_BOX)
    return (
        node.get('x') or 0,
        node.get('y') or 0,
        node.get('width') or smallest[0],
        node.get('height') or smallest[1],
    )


def marked_id(node: dict) -> str | None:
    """The id of the element a drawing marks and follows."""
    on = node.get('on')
    if not isinstance(on, dict) or not isinstance(on.get('id'), str):
        return None
    box = on.get('box')
    if not isinstance(box, list) or len(box) != 4 or not all(isinstance(value, (int, float)) for value in box):
        return None
    return on['id'] if box[2] > 0 and box[3] > 0 else None


def refit_ink(nodes: dict) -> None:
    """Move and stretch drawings with the elements they mark. Keep in step with refitInk in elements.ts."""
    for id, node in nodes.items():
        target = nodes.get(marked_id(node))
        if not target or not _box(node):
            continue
        box = [round(value) for value in _placed_box(target)]
        old_x, old_y, old_width, old_height = node['on']['box']
        if box == [old_x, old_y, old_width, old_height]:
            continue
        across, down = box[2] / old_width, box[3] / old_height
        nodes[id] = {
            **node,
            'x': round(box[0] + (node['x'] - old_x) * across),
            'y': round(box[1] + (node['y'] - old_y) * down),
            'width': max(1, round(node['width'] * across)),
            'height': max(1, round(node['height'] * down)),
            'strokes': [
                [[round(p[0] * across, 1), round(p[1] * down, 1), *p[2:]] for p in stroke]
                for stroke in strokes_of(node)
            ],
            'on': {'id': node['on']['id'], 'box': box},
        }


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
    deadline = time.monotonic() + OPERATIONS_BUDGET_SECONDS
    added = 0

    def check_budget():
        if time.monotonic() > deadline:
            raise CanvasOperationError(f'Operations exceeded {OPERATIONS_BUDGET_SECONDS}s, send fewer at once')

    def count_added():
        nonlocal added
        added += 1
        if added > MAX_ELEMENTS:
            raise CanvasOperationError(f'One request adds at most {MAX_ELEMENTS} elements')

    # Nodes added without a place in one request are laid out together, as one diagram.
    added_batch = _new_id(())

    def add_node(node: dict) -> str:
        count_added()
        id = node.get('id') or _new_id(ChainMap(nodes, edges))
        if not isinstance(id, str) or id in nodes or id in edges:
            raise CanvasOperationError(f'Id "{id}" is already used on this canvas')
        node = _clean_node(node)
        if needs_place(node) and 'layout' not in node:
            node['layout'] = {'batch': added_batch, 'direction': 'TB'}
        nodes[id] = {**node, **stamp}
        return id

    def add_edge(edge: dict) -> str:
        count_added()
        id = edge.get('id') or _new_id(ChainMap(nodes, edges))
        if not isinstance(id, str) or id in nodes or id in edges:
            raise CanvasOperationError(f'Id "{id}" is already used on this canvas')
        edges[id] = {**_clean_edge(edge, nodes), **stamp}
        return id

    def draw(operation: dict) -> str:
        around, on = operation.get('around'), operation.get('on')
        target = around or on
        if target and (target not in nodes or nodes[target].get('type') == 'point'):
            raise CanvasOperationError(f'"{target}" is not a node on this canvas')
        box = _placed_box(nodes[target]) if target else (0, 0, 0, 0)
        if around:
            strokes = [_ring(box)]
        else:
            if not isinstance(operation.get('path'), str):
                raise CanvasOperationError('Drawing needs a path, or around: the id of the node to circle')
            x, y = operation.get('x') or 0, operation.get('y') or 0
            if not all(isinstance(value, (int, float)) for value in (x, y)):
                raise CanvasOperationError('x and y are numbers')
            strokes = [
                [(box[0] + x + px, box[1] + y + py) for px, py in stroke] for stroke in path_strokes(operation['path'])
            ]
        node = {
            **{key: operation.get(key) for key in ('id', 'tool', 'strokeWidth')},
            'type': 'drawing',
            'color': operation.get('color') or ('3' if operation.get('tool') == 'highlighter' else None),
            **_ink(strokes),
        }
        if target:
            node['on'] = {'id': target, 'box': [round(value) for value in box]}
        return add_node(node)

    def remove(ids: list[str]):
        known = nodes.keys() | edges.keys()
        marks: dict[str, list[str]] = {}
        for mark_id, node in nodes.items():
            if target := marked_id(node):
                marks.setdefault(target, []).append(mark_id)
        removed = set()
        queue = list(ids)
        for id in queue:
            if id in nodes:
                del nodes[id]
                removed.add(id)
                # What was drawn on it goes with it.
                queue += marks.get(id, [])
            elif id in edges:
                del edges[id]
            # It may have gone already, with an element named before it.
            elif id not in known:
                raise CanvasOperationError(f'"{id}" is not on this canvas')
        for edge_id in [
            edge_id for edge_id, edge in edges.items() if edge['fromNode'] in removed or edge['toNode'] in removed
        ]:
            del edges[edge_id]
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
            if node.get('type') in ('text', 'ref', 'file', 'html', 'group') and node.get('shape') != 'lifeline'
        ]
        ids = ids or movable
        movable_ids = set(movable)
        for id in ids:
            if id not in movable_ids:
                raise CanvasOperationError(f'"{id}" is not a box or group that can be laid out')
        batch = _new_id(())
        # A group keeps what is inside it now as its members, so it wraps them again where they land.
        boxes = {id: _box(nodes[id]) for id in ids}
        laid_out = {}
        depth: dict[str, int] = {}
        for id in ids:
            check_budget()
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
                for member in layout['members']:
                    depth[member] = depth.get(member, 0) + 1
                    if depth[member] > MAX_GROUP_DEPTH:
                        raise CanvasOperationError(f'Groups nest at most {MAX_GROUP_DEPTH} deep')
            # Boxes keep their measured size; a group's comes from what it wraps.
            dropped = ('x', 'y', 'width', 'height') if node.get('type') == 'group' else ('x', 'y')
            laid_out[id] = {**{k: v for k, v in node.items() if k not in dropped}, 'layout': layout, **stamp}
        nodes.update(laid_out)
        return ids

    for index, operation in enumerate(operations):
        try:
            if not isinstance(operation, dict):
                raise CanvasOperationError('Each operation is an object with an action')
            check_budget()
            action = operation.get('action')
            if action == 'add_node':
                applied.append({'action': action, 'id': add_node(operation.get('node') or {})})
            elif action == 'add_edge':
                applied.append({'action': action, 'id': add_edge(operation.get('edge') or {})})
            elif action == 'update':
                id, changes = operation.get('id'), operation.get('changes') or {}
                if id in nodes:
                    node = nodes[id]
                    if (
                        node.get('type') == 'file'
                        and not node.get('name')
                        and ('width' in changes) != ('height' in changes)
                    ):
                        # An image keeps its proportions.
                        side, other = ('width', 'height') if 'width' in changes else ('height', 'width')
                        changes = {**changes, other: round(node[other] * changes[side] / node[side])}
                    if changes.get('type') == 'html' and node.get('type') != 'html':
                        # A box that becomes a page is no longer the size of its text.
                        node = {key: value for key, value in node.items() if key not in ('width', 'height')}
                    if changes.get('height'):
                        changes = {**changes, 'fit': None}
                    nodes[id] = {**_clean_node({**node, **changes}), **stamp}
                elif id in edges:
                    edges[id] = {**_clean_edge({**edges[id], **changes}, nodes), **stamp}
                else:
                    raise CanvasOperationError(f'"{id}" is not on this canvas')
                applied.append({'action': action, 'id': id})
            elif action == 'remove':
                ids = operation.get('ids') or []
                if ids:
                    remove(ids)
                applied.append({'action': action, 'ids': ids})
            elif action == 'draw':
                applied.append({'action': action, 'id': draw(operation)})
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
                    'action must be add_node, add_edge, draw, update, remove, clear, mermaid or layout'
                )
        except CanvasOperationError as e:
            raise CanvasOperationError(f'Operation {index}: {e}') from None

    place_unplaced(nodes, edges)
    refit_ink(nodes)
    return {**data, 'nodes': nodes, 'edges': edges}, applied


async def read_file(file_id: str, user, max_bytes: int) -> tuple[bytes, str] | None:
    """A file's contents and name, if this user may see it."""
    from open_webui.models.files import Files
    from open_webui.storage.provider import Storage
    from open_webui.utils.access_control.files import has_access_to_file

    file = await Files.get_file_by_id(file_id, content=False)
    if not file or not file.path:
        return None
    if file.user_id != user.id and user.role != 'admin' and not await has_access_to_file(file.id, 'read', user):
        return None

    def read():
        with open(Storage.get_file(file.path), 'rb') as stored:
            return stored.read(max_bytes + 1)

    data = await asyncio.to_thread(read)
    if len(data) > max_bytes:
        raise ValueError(f'it is over {max_bytes // 1024 // 1024} MiB')
    return data, (file.meta or {}).get('name') or file.filename


async def read_html(file_id: str, user) -> str | None:
    """The page of an HTML node, if this user may see it."""
    page = await read_file(file_id, user, MAX_FILE_BYTES)
    return page[0].decode('utf-8', errors='replace') if page else None


def check_html(html: str) -> None:
    """Refuse a page that could not run on a canvas, while the model can still fix it."""
    if not html.strip():
        raise ValueError('it is empty')
    if len(html.encode('utf-8', errors='replace')) > MAX_HTML_BYTES:
        raise ValueError(f'it is over {MAX_HTML_BYTES // 1024} KiB')
    if re.search(r'<script\b[^<>]*\s(?:src|type\s*=\s*["\']?module)\b', html, re.IGNORECASE):
        raise ValueError('scripts must be classic and inline: a canvas page has no network. Chart.js is built in')


async def place_files(operations: list, canvas_id: str, request, user, metadata: dict) -> list:
    """Copy each file and page the operations place to this canvas, so everyone who can open the canvas sees it."""
    from fastapi import UploadFile
    from open_webui.models.files import Files
    from open_webui.routers.files import upload_file_handler
    from open_webui.routers.images import get_image_data_url, upload_image
    from open_webui.utils.files import FILE_CONTENT_URL_PATTERN, get_image_base64_from_url
    from open_webui.utils.machines import get_machine_file

    async def upload(data: bytes, name: str, content_type: str, source: dict | None = None):
        return await upload_file_handler(
            request,
            file=UploadFile(
                file=io.BytesIO(data), filename=name, headers=Headers({'content-type': content_type}), size=len(data)
            ),
            # Browsers sync a linked file only if its upload says so: any editor can change the node.
            metadata={'canvas_id': canvas_id, 'source': source},
            process=False,
            user=user,
        )

    async def place(element: dict) -> dict:
        url = element['file']
        file_id = match.group(1) if (match := FILE_CONTENT_URL_PATTERN.match(url)) else url
        file = await Files.get_file_by_id(file_id)
        from_machine = url.startswith('/') or ntpath.isabs(url)
        name = None
        if file:
            stored = await read_file(file.id, user, MAX_FILE_BYTES)
            if not stored:
                raise ValueError('it was not found')
            data, name = stored
        elif from_machine:
            data = await get_machine_file(request, user, metadata, url, max_bytes=MAX_FILE_BYTES)
            name = re.split(r'[\\/]', url)[-1]
        else:
            data_url = url if url.startswith('data:') else await get_image_base64_from_url(url, user)
            if not data_url:
                raise ValueError('it could not be read')
            data = base64.b64decode(data_url.split(',', 1)[1])
        source = None
        if file is None and from_machine:
            source = {'machine': metadata.get('machine_id'), 'path': url, 'user': user.id}
        if name and ntpath.splitext(name)[1].lower() not in IMAGE_EXTENSIONS:
            if not file or ((file.meta or {}).get('data') or {}).get('canvas_id') != canvas_id:
                file = await upload(data, name, mimetypes.guess_type(name)[0] or 'application/octet-stream', source)
            return {'label': name, **element, 'type': 'file', 'file': file.id, 'name': name, 'source': source}
        content_type = (await asyncio.to_thread(get_image_data_url, data)).split(';', 1)[0].removeprefix('data:')
        with Image.open(io.BytesIO(data)) as image:
            width, height = ImageOps.exif_transpose(image).size

        if not file or ((file.meta or {}).get('data') or {}).get('canvas_id') != canvas_id:
            file, _ = await upload_image(
                request, data, content_type, {'canvas_id': canvas_id, 'source': source}, user, name='image'
            )
        size = {'width': element.get('width'), 'height': element.get('height')}
        if not size['width']:
            size['width'] = round(size['height'] * width / height) if size['height'] else width
        if not size['height']:
            size['height'] = round(size['width'] * height / width)
        label = (file.meta or {}).get('name') or file.filename
        return {'label': label, **element, 'type': 'file', 'file': file.id, 'name': None, 'source': source, **size}

    async def place_html(element: dict) -> dict:
        # Stored on its own: the live document keeps every version of a node, and moving one is a version.
        html = element['html']
        element = {key: value for key, value in element.items() if key != 'html'}
        check_html(html)
        file = await upload(html.encode('utf-8', errors='replace'), 'page.html', 'text/html')
        return {**element, 'type': 'html', 'file': file.id, **({} if element.get('height') else {'fit': True})}

    placed = []
    for index, operation in enumerate(operations):
        key = {'add_node': 'node', 'update': 'changes'}.get(
            operation.get('action') if isinstance(operation, dict) else None
        )
        element = operation.get(key) if key else None
        if isinstance(element, dict) and element.get('source') is not None:
            # Only a file this call reads from a machine is linked to it.
            element = {field: value for field, value in element.items() if field != 'source'}
            operation = {**operation, key: element}
        if isinstance(element, dict) and isinstance(element.get('html'), str):
            try:
                operation = {**operation, key: await place_html(element)}
            except Exception as e:
                raise CanvasOperationError(f'Operation {index}: cannot use the HTML: {e}') from e
        elif isinstance(element, dict) and element.get('type') == 'html' and 'file' in element:
            raise CanvasOperationError(f'Operation {index}: an HTML node takes html, the page itself, not a file')
        elif isinstance(element, dict) and isinstance(element.get('file'), str):
            try:
                operation = {**operation, key: await place(element)}
            except Exception as e:
                raise CanvasOperationError(
                    f'Operation {index}: cannot use the file "{element["file"][:200]}": {e}'
                ) from e
        placed.append(operation)
    return placed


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
    """A box, ref, image, page or group with no position yet; ink and free arrow ends always have one."""
    return node.get('type') in ('text', 'ref', 'file', 'html', 'group') and node.get('x') is None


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

        origin_x = max([origin_x] + [nodes[id]['x'] + nodes[id]['width'] for id, _ in batch])


# Mermaid


MERMAID_SKIP = re.compile(r'^(%%|classDef\b|class\b|style\b|linkStyle\b|click\b|direction\b)')
MERMAID_ID = r'[A-Za-z0-9_]+(?:[.-](?![-.>=])[A-Za-z0-9_]+)*'
MERMAID_SHAPE = (
    r'\[\[.*?\]\]|\[\(.*?\)\]|\[/.*?/\]|\[\\.*?\\\]|\(\(\(.*?\)\)\)|\(\(.*?\)\)|\(\[.*?\]\)'
    r'|\[.*?\]|\(.*?\)|\{\{.*?\}\}|\{.*?\}|>.*?\]'
).replace('.*?', r'(?:\s*"[^"]*"\s*|.*?)')
MERMAID_NODE = re.compile(rf'\s*({MERMAID_ID})\s*({MERMAID_SHAPE})?(?::::\w+)?\s*')
MERMAID_LINK = re.compile(r'\s*(<)?(-{2,}|={2,}|-\.+-)(>|x|o)?\s*(?:\|(\s*"[^"]*"\s*|[^|]*)\|)?\s*')
MERMAID_LABEL = r'[-=][>xo]?\s*\|(?:\s*"[^"]*"\s*|[^|]*)\||\B"[^"]*"\B|[\[({][^\[\](){}"]*[\])}]|\w>[^\[\]">]*\]'
# "A -- text --> B" is "A -->|text| B" written another way.
MERMAID_LINK_TEXT = re.compile(
    rf'{MERMAID_LABEL}|(?<![-=.])(--|==|-\.)(\s*"[^"]*"\s*|\s+[^-=.>|\s][^>|]*?\s)(-{{2,}}>?|={{2,}}>?|-\.-+>|\.-+>?)'
)
# A semicolon ends a statement, but not inside a label.
MERMAID_STATEMENT = re.compile(
    rf'(?:{MERMAID_LABEL}|(?<![-=.])(--|==|-\.)\s(?:(?!--|==|-\.|\.-)[^>|"])+\s(?:\1|\.)[-=>]++(?!\s*\|)|[^;])+'
)
MERMAID_MESSAGE = re.compile(r'^(?>(.*?\S)\s*(--?>>|--?>|--?x|--?\))\s*[+-]?\s*)([^:]*[^:\s])\s*:\s*(.*)$')
MERMAID_PARTICIPANT = re.compile(r'^(?:participant|actor)\s+(\S+)(?:\s+as\s+(.+))?$')
MAX_MERMAID_LENGTH = 200_000
MAX_MERMAID_STATEMENT_LENGTH = 1_000


def _mermaid_text(text: str) -> str:
    text = text.strip()
    if len(text) >= 2 and text[0] == text[-1] == '"':
        text = text[1:-1]
    text = re.sub(r'<br\s*/?>', '\n', text)
    return re.sub(r'&#\w+;|#(\d{1,6});|[&#](\w+;)', _mermaid_character, text).strip()


def _mermaid_character(match: re.Match) -> str:
    """The character a code such as &gt;, #gt;, &#62; or #62; stands for."""
    number, name = match.groups()
    if name:
        return html.entities.html5.get(name, match.group())
    if not number:
        return html.unescape(match.group())
    character = chr(int(number))
    return character if character.isprintable() else match.group()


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
    if len(source) > MAX_MERMAID_LENGTH:
        raise CanvasOperationError(f'Mermaid source is at most {MAX_MERMAID_LENGTH} characters')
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
            group['members'][id] = True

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
        for part in MERMAID_STATEMENT.finditer(line):
            statement = part.group().strip()
            if not statement or MERMAID_SKIP.match(statement):
                continue
            if len(statement) > MAX_MERMAID_STATEMENT_LENGTH:
                raise CanvasOperationError(f'Mermaid: a statement is at most {MAX_MERMAID_STATEMENT_LENGTH} characters')
            if statement.startswith('subgraph'):
                if len(stack) >= MAX_GROUP_DEPTH:
                    raise CanvasOperationError(f'Mermaid: subgraphs nest at most {MAX_GROUP_DEPTH} deep')
                rest = statement[len('subgraph') :].strip()
                match = re.match(rf'({MERMAID_ID})\s*(\[.*\])?$', rest)
                if match:
                    id = match.group(1)
                    title = _mermaid_shape(match.group(2))[0] if match.group(2) else id
                else:
                    id, title = f'group{len(groups)}', _mermaid_text(rest)
                group = {'id': id, 'label': title, 'members': {}}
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
                if len(edges) + len(sources) * len(targets) > MAX_ELEMENTS:
                    raise CanvasOperationError(f'Mermaid: one request adds at most {MAX_ELEMENTS} elements')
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
                'layout': {**layout, 'members': list(group['members'])},
            }
        }
        for group in groups
        if group['id'] not in nodes
    ]
    # Groups come after their members, so their member ids are known when they are added.
    return [{'node': node} for node in nodes.values()] + items + [{'edge': edge} for edge in edges]


def _link_with_text(match: re.Match) -> str:
    opening, text, closing = match.group(1), match.group(2), match.group(3)
    if not opening:
        return match.group()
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
            data, applied = await asyncio.to_thread(apply_operations, canvas.data, operations, user_id)
            return await Canvases.update_canvas_by_id(canvas_id, data=data), applied

        # Someone has it open: change the live document as a peer, so their edits and ours both land.
        doc = Y.Doc()
        updates = await YDOC_MANAGER.get_updates(document_id)
        for update in updates:
            doc.apply_update(bytes(update))
        maps = {key: doc.get(key, type=Y.Map) for key in CANVAS_MAPS}
        base = {key: maps[key].to_py() for key in CANVAS_MAPS} if updates else canvas.data
        data, applied = await asyncio.to_thread(apply_operations, base, operations, user_id)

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
    shown = {key: value for key, value in element.items() if key not in (*STAMP_FIELDS, 'route', 'on', 'source')}
    for key in ('points', 'strokes'):
        if key in shown:
            shown[key] = hashlib.sha1(json.dumps(shown[key]).encode()).hexdigest()[:12]
    return shown


def _box(node: dict) -> tuple[float, float, float, float] | None:
    if not all(isinstance(node.get(key), (int, float)) for key in ('x', 'y', 'width', 'height')):
        return None
    return node['x'], node['y'], node['x'] + node['width'], node['y'] + node['height']


def _inside(point: tuple[float, float], box) -> bool:
    return box[0] <= point[0] <= box[2] and box[1] <= point[1] <= box[3]


def describe_ink(node: dict, nodes: dict, boxes: dict) -> str:
    """Where a stroke or line sits, by the elements it touches: plain geometry, no tuned distances."""
    points = [point for stroke in strokes_of(node) for point in stroke]
    if not points or not isinstance(node.get('x'), (int, float)):
        return 'not placed yet'
    absolute = [(node['x'] + p[0], node['y'] + p[1]) for p in points]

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

        def part(id):
            # On an image or a page, which part of it it marks.
            if nodes[id].get('type') not in ('file', 'html'):
                return ''
            left, top, right, bottom = boxes[id]
            across = [round(100 * (min(max(x, left), right) - left) / (right - left)) for x in bounds[::2]]
            down = [round(100 * (min(max(y, top), bottom) - top) / (bottom - top)) for y in bounds[1::2]]
            return f' at {across[0]}-{across[1]}% from its left and {down[0]}-{down[1]}% from its top'

        named = 'over ' + ', '.join(name(id) + part(id) for id in over[:MAX_NAMED_ELEMENTS])
        return named + (f' and {len(over) - MAX_NAMED_ELEMENTS} more' if len(over) > MAX_NAMED_ELEMENTS else '')
    if not boxes:
        return 'on an empty canvas'
    center = ((bounds[0] + bounds[2]) / 2, (bounds[1] + bounds[3]) / 2)
    nearest = min(
        boxes,
        key=lambda id: math.dist(center, ((boxes[id][0] + boxes[id][2]) / 2, (boxes[id][1] + boxes[id][3]) / 2)),
    )
    return f'in empty space; the nearest element is {name(nearest)}'


def describe_drawings(nodes: dict) -> dict[str, str]:
    """What the drawings and lines of a canvas show, by id, as many as fit the budget."""
    boxes = {
        id: box for id, other in nodes.items() if other.get('type') not in ('drawing', 'line') and (box := _box(other))
    }
    deadline = time.thread_time() + OPERATIONS_BUDGET_SECONDS
    descriptions, length = {}, 0
    for id, node in reversed(nodes.items()):
        if node.get('type') in ('drawing', 'line'):
            if length > MAX_DESCRIPTIONS_LENGTH or time.thread_time() > deadline:
                break
            descriptions[id] = describe_ink(node, nodes, boxes)
            length += len(descriptions[id])
    return descriptions


async def resolve_refs(nodes: dict, user) -> dict:
    """Each ref node's live state, as far as this user may see it."""
    from open_webui.models.artifacts import Artifacts
    from open_webui.models.chats import Chats
    from open_webui.models.folders import Folders
    from open_webui.models.notes import Notes
    from open_webui.models.tasks import Tasks, task_statuses
    from open_webui.models.users import Users
    from open_webui.utils.access_control.artifacts import has_artifact_access
    from open_webui.utils.access_control.notes import has_note_access
    from open_webui.utils.access_control.tasks import has_task_access
    from open_webui.utils.artifacts import can_use_artifacts

    is_admin = user.role == 'admin'
    states, resolved = {}, {}
    for id, node in nodes.items():
        ref = node.get('ref') if node.get('type') == 'ref' else None
        if not ref:
            continue
        key = str(ref)
        if key in resolved:
            states[id] = resolved[key]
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
        elif ref['type'] == 'artifact':
            artifact = await Artifacts.get_artifact_by_id(ref['id'])
            if (
                artifact
                and await can_use_artifacts(user)
                and (is_admin or await has_artifact_access(user.id, artifact, 'read'))
            ):
                state = {'title': artifact.title, 'href': f'/artifacts/{artifact.id}'}
        elif ref['type'] == 'user':
            other = await Users.get_user_by_id(ref['id'])
            if other:
                state = {'title': other.name}
        states[id] = resolved[key] = state or {'unavailable': True}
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


async def view_canvas(
    canvas: CanvasModel, user, view_key: str | None = None, html_ids: list[str] | None = None
) -> dict:
    """The canvas for a model: its elements and the user's selection, and with a view_key, what changed since that
    view last looked. The pages of HTML nodes are long, so they come only for html_ids."""
    from open_webui.models.files import Files
    from open_webui.models.users import Users

    data = await read_canvas_data(canvas)
    node_fields, edge_fields = (*NODE_FIELDS, *STAMP_FIELDS), (*EDGE_FIELDS, *STAMP_FIELDS)
    nodes = {id: {k: v for k, v in node.items() if k in node_fields} for id, node in data['nodes'].items()}
    edges = {id: {k: v for k, v in edge.items() if k in edge_fields} for id, edge in data['edges'].items()}
    descriptions = {}
    if any(node.get('type') in ('drawing', 'line') for node in nodes.values()):
        descriptions = await asyncio.get_running_loop().run_in_executor(CANVAS_EXECUTOR, describe_drawings, nodes)
    refs = await resolve_refs(nodes, user)
    pages = {
        id: await read_html(nodes[id]['file'], user)
        for id in html_ids or []
        if nodes.get(id, {}).get('type') == 'html' and isinstance(nodes[id].get('file'), str)
    }

    linked = {}
    for id, node in nodes.items():
        source = node.get('source')
        # Paths on someone else's machine are theirs.
        if node.get('type') != 'file' or not isinstance(source, dict) or source.get('user') != user.id:
            continue
        file = await Files.get_file_by_id_and_user_id(node.get('file'), user.id)
        file_data = ((file.meta or {}).get('data') or {}) if file else {}
        uploaded = file_data.get('source')
        if (
            uploaded
            and file_data.get('canvas_id') == canvas.id
            and uploaded.get('machine') == source.get('machine')
            and uploaded.get('path') == source.get('path')
        ):
            linked[id] = uploaded.get('path')

    def shown_node(id, node):
        if node.get('type') in ('drawing', 'line'):
            description = descriptions.get(id, 'not described: there is too much on this canvas')
            shown = {'id': id, 'type': node['type'], 'description': description}
            for key in ('x', 'y', 'width', 'height', 'tool', 'color', 'strokeWidth', 'dashed', 'toEnd'):
                if key in node:
                    shown[key] = node[key]
            if marked_id(node) in nodes:
                shown['on'] = marked_id(node)
            return shown
        shown = {'id': id, **{k: v for k, v in node.items() if k not in (*STAMP_FIELDS, 'layout', 'fit', 'source')}}
        if id in linked:
            shown['linked_to'] = linked[id]
        if node.get('type') == 'html':
            # Where the page is stored means nothing to a model.
            shown.pop('file', None)
            if id in pages:
                shown['html'] = pages[id]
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
                automatic = {'layout', 'points', 'strokes'}
                if element.get('type') not in ('group', 'drawing', 'line', 'file', 'html'):
                    automatic |= {'width', 'height'}
                # Nor is fitting a page's height.
                if seen[id].get('fit'):
                    automatic |= {'height', 'fit'}
                # A drawing that follows the element it marks moves by itself.
                follows = marked_id(element) in elements
                if follows:
                    automatic |= {'x', 'y', 'width', 'height'}
                if seen[id].get('x') is None:
                    automatic |= {'x', 'y'}
                fields = {
                    key: {'was': seen[id].get(key), 'now': now.get(key)}
                    for key in seen[id].keys() | now.keys()
                    if seen[id].get(key) != now.get(key) and key not in automatic
                }
                redrawn = not follows and any(seen[id].get(key) != now.get(key) for key in ('points', 'strokes'))
                if not fields and not redrawn:
                    continue
                change = {'change': 'changed', 'id': id, 'by': await who(element), 'fields': fields}
                if redrawn:
                    change['redrawn'] = True
                changes.append(change)
        changes += [{'change': 'removed', 'id': id, 'was': seen[id]} for id in seen if id not in elements]

    if view_key:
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
        **(
            {'changes_since_last_view': changes if changes is not None else 'first view in this chat'}
            if view_key
            else {}
        ),
        'selection': [id for id in selection if id in elements],
        'comments': await canvas_comments(canvas.id, nodes),
    }


# Drawing a canvas, for when no browser shows it


# Keep these in step with elements.ts.
COLOR_VALUES = dict(zip(COLORS, ('#fb464c', '#e9973f', '#e0de71', '#44cf6e', '#53dfdd', '#a882ff')))
INK_WIDTH = {'pen': 2, 'highlighter': 14}
# As close as the canvas zooms in (MAX_ZOOM in elements.ts).
MAX_ZOOM = 4
SCREENSHOT_BUDGET_SECONDS = 15
MAX_DRAWN_POINTS = 1_000_000
MAX_TEXT_LENGTH = 10_000
MAX_PIXELS_AWAY = 500_000
MAX_IMAGE_PIXELS = 50_000_000
SIDE_DIRECTIONS = {'top': (0, -1), 'right': (1, 0), 'bottom': (0, 1), 'left': (-1, 0)}


def color_value(color) -> str | None:
    """A preset or hex color as hex; None for no color, or for anything a client made up."""
    if not isinstance(color, str):
        return None
    return COLOR_VALUES.get(color) or (color if HEX_COLOR.fullmatch(color) else None)


def _arc(y: float, up: int, start: float, end: float) -> list[tuple[float, float]]:
    """Half of a cylinder's rim, from one side to the other."""
    return [
        (start + (end - start) * (1 - math.cos(math.pi * step / 24)) / 2, y - up * 12 * math.sin(math.pi * step / 24))
        for step in range(25)
    ]


# In a 100 by 100 box, stretched to the node's.
OUTLINES = {
    'diamond': [(50, 0), (100, 50), (50, 100), (0, 50)],
    'hexagon': [(18, 0), (82, 0), (100, 50), (82, 100), (18, 100), (0, 50)],
    'parallelogram': [(15, 0), (100, 0), (85, 100), (0, 100)],
    'cylinder': [*_arc(12, 1, 0, 100), *_arc(88, -1, 100, 0)],
    'speech': [(0, 0), (100, 0), (100, 76), (36, 76), (20, 100), (24, 76), (0, 76)],
    'cloud': [
        *_curve((26, 92), (10, 92), (0, 80), (3, 66)),
        *_curve((3, 66), (5, 55), (14, 49), (24, 51)),
        *_curve((24, 51), (22, 33), (38, 20), (54, 25)),
        *_curve((54, 25), (62, 9), (86, 11), (90, 31)),
        *_curve((90, 31), (102, 34), (104, 54), (95, 63)),
        *_curve((95, 63), (103, 76), (92, 92), (78, 92)),
    ],
}


def _edge_line(edge: dict, start: tuple, end: tuple) -> tuple[list, tuple]:
    """An arrow's path between two boxes and where its label sits, as CanvasEdge.svelte draws them."""
    (ax, ay), (bx, by) = (((box[0] + box[2]) / 2, (box[1] + box[3]) / 2) for box in (start, end))
    if edge.get('order') is not None:
        y = start[1] + SEQUENCE_ROW * (edge['order'] + 1.5)
        if ax == bx:
            right, below = ax + SEQUENCE_ROW, y + SEQUENCE_ROW / 2
            return [(ax, y), (right, y), (right, below), (ax, below)], (right, y - SEQUENCE_ROW / 4)
        return [(ax, y), (bx, y)], ((ax + bx) / 2, y - SEQUENCE_ROW / 4)

    route = edge.get('route')
    if route and all(
        key == [round(box[0]), round(box[1]), round(box[2] - box[0]), round(box[3] - box[1])]
        for key, box in ((route['from'], start), (route['to'], end))
    ):
        points = [tuple(point) for point in route['points']]
        line = points[:1]
        for turn, after in zip(points[1:-1], points[2:]):
            line += _curve(line[-1], turn, ((turn[0] + after[0]) / 2, (turn[1] + after[1]) / 2))
        return [*line, points[-1]], tuple(route.get('label') or points[len(points) // 2])

    if abs(bx - ax) > abs(by - ay):
        facing = ('right', 'left') if bx > ax else ('left', 'right')
    else:
        facing = ('bottom', 'top') if by > ay else ('top', 'bottom')
    ends = []
    for box, (x, y), side in (
        (start, (ax, ay), edge.get('fromSide') or facing[0]),
        (end, (bx, by), edge.get('toSide') or facing[1]),
    ):
        dx, dy = SIDE_DIRECTIONS[side]
        ends.append(((x + dx * (box[2] - box[0]) / 2, y + dy * (box[3] - box[1]) / 2), (dx, dy)))
    controls = []
    for ((x, y), (dx, dy)), ((to_x, to_y), _) in (ends, ends[::-1]):
        ahead = (to_x - x) * dx + (to_y - y) * dy
        reach = ahead / 2 if ahead >= 0 else 6.25 * math.sqrt(-ahead)
        controls.append((x + dx * reach, y + dy * reach))
    line = _curve(ends[0][0], *controls, ends[1][0])
    return line, line[len(line) // 2]


async def read_images(nodes: dict, user) -> dict[str, bytes]:
    """The pictures of a canvas's image nodes that this user may see."""
    from open_webui.utils.files import get_image_base64_from_file_id

    images, contents = {}, {}
    for id, node in nodes.items():
        if node.get('type') == 'file' and not node.get('name') and isinstance(node.get('file'), str):
            file_id = node['file']
            if file_id not in contents:
                data_url = await get_image_base64_from_file_id(file_id, user)
                contents[file_id] = base64.b64decode(data_url.split(',', 1)[1]) if data_url else None
            if contents[file_id]:
                images[id] = contents[file_id]
    return images


def draw_canvas(nodes: dict, edges: dict, refs: dict, images: dict, ids: list[str] | None = None) -> str | None:
    """The saved canvas, or the part of it these elements take up, as a PNG data URI; None when nothing is there."""

    def font(size):
        try:
            return ImageFont.truetype(FRONTEND_BUILD_DIR / 'assets/fonts/Inter-Variable.ttf', size)
        except OSError:
            return ImageFont.load_default(size)

    framed_ids = set(ids) if ids else None
    last_rest = time.thread_time()
    deadline = last_rest + SCREENSHOT_BUDGET_SECONDS

    def check_budget():
        """Stops a drawing that takes too long, and rests now and then so that others are served."""
        nonlocal last_rest
        now = time.thread_time()
        if now > deadline:
            raise CanvasOperationError(f'Drawing exceeded {SCREENSHOT_BUDGET_SECONDS}s, show fewer elements with ids')
        if now - last_rest > 0.005:
            time.sleep((now - last_rest) / 5)
            last_rest = now

    def clip(text: str | None) -> str:
        return (text or '')[:MAX_TEXT_LENGTH]

    measure = font(13).getlength
    nodes = {id: node for id, node in nodes.items() if node.get('x') is not None and node.get('y') is not None}
    ink_points = sum(len(stroke) for node in nodes.values() for stroke in strokes_of(node))
    # An arrow's points become curves, so they weigh more.
    arrow_points = sum(10 * len((edge.get('route') or {}).get('points') or [0]) for edge in edges.values())
    if ink_points + arrow_points > MAX_DRAWN_POINTS:
        raise CanvasOperationError('The lines of this canvas have too many points to draw')
    for id, node in nodes.items():
        # A box no browser has laid out yet is at its smallest: widen it to its text, and what marks it with it.
        if 'layout' in node and node['type'] == 'text':
            check_budget()
            width = _placed_box(node)[2]
            text_width = max(measure(line) for line in clip(node.get('text')).split('\n')) + 24
            spill = max(0, text_width - width) / 2
            nodes[id] = {**node, 'x': node['x'] - spill, 'width': width + 2 * spill}
    refit_ink(nodes)
    boxes = {}
    for id, node in nodes.items():
        x, y, width, height = _placed_box(node)
        # An arrow's free end is a place, with no size.
        boxes[id] = (x, y, x, y) if node['type'] == 'point' else (x, y, x + width, y + height)
    if not boxes:
        return None

    lines = {
        id: _edge_line(edge, boxes[edge['fromNode']], boxes[edge['toNode']])
        for id, edge in edges.items()
        if edge['fromNode'] in boxes and edge['toNode'] in boxes
    }
    ink = {
        id: [[(node['x'] + p[0], node['y'] + p[1]) for p in stroke] for stroke in strokes_of(node) if len(stroke) > 1]
        for id, node in nodes.items()
        if id in boxes and node['type'] in ('drawing', 'line')
    }

    def framed(elements: dict) -> list:
        return [(id, element) for id, element in elements.items() if framed_ids is None or id in framed_ids]

    corners = [corner for _, box in framed(boxes) for corner in (box[:2], box[2:])]
    corners += [point for _, (line, label) in framed(lines) for point in (*line, label)]
    corners += [point for _, strokes in framed(ink) for line in strokes for point in line]
    # A group's title sits above it.
    corners += [(box[0], box[1] - 24) for id, box in framed(boxes) if nodes[id]['type'] == 'group']
    if not corners:
        return None
    margin = 20
    left, top = min(x for x, _ in corners) - margin, min(y for _, y in corners) - margin
    width = max(x for x, _ in corners) + margin - left
    height = max(y for _, y in corners) + margin - top
    # As in the browser: sharp, but no bigger than a screen, here a 4K one.
    scale = min(MAX_ZOOM if ids else 2, 3840 / width, 2160 / height)

    image = Image.new('RGB', (math.ceil(width * scale), math.ceil(height * scale)), 'white')
    draw = ImageDraw.Draw(image, 'RGBA')

    def clamp(pixels: float) -> float:
        return max(-MAX_PIXELS_AWAY, min(MAX_PIXELS_AWAY, pixels))

    def at(points):
        check_budget()
        return [(clamp((x - left) * scale), clamp((y - top) * scale)) for x, y in points]

    def thick(size):
        return max(1, round(min(size * scale, image.width + image.height)))

    def is_outside(points: list, margin: float = 0) -> bool:
        xs, ys = [x for x, _ in points], [y for _, y in points]
        return (
            max(xs) < left - margin
            or max(ys) < top - margin
            or min(xs) > left + width + margin
            or min(ys) > top + height + margin
        )

    text_font, label_font = font(thick(13)), font(thick(12))

    def stroke(points, color, size, dash=None, target: ImageDraw.ImageDraw = draw):
        points = at(points)
        if not dash:
            for start in range(0, len(points) - 1, 8):
                check_budget()
                target.line(points[start : start + 10], fill=color, width=thick(size), joint='curve')
            return
        on, off = (thick(part) for part in dash)
        walked = 0
        for (ax, ay), (bx, by) in zip(points, points[1:]):
            length = math.dist((ax, ay), (bx, by))
            # Dashes carry on around corners.
            mark = -(walked % (on + off))
            while mark < length:
                check_budget()
                a, b = max(mark, 0), min(mark + on, length)
                if a < b:
                    ends = [(ax + (bx - ax) * part / length, ay + (by - ay) * part / length) for part in (a, b)]
                    target.line(ends, fill=color, width=thick(size))
                mark += on + off
            walked += length

    def tip(line, color):
        (x, y) = line[-1]
        before = next((point for point in reversed(line) if point != line[-1]), None)
        if before:
            length = math.dist(before, (x, y))
            dx, dy = (x - before[0]) / length, (y - before[1]) / length
            back = (x - dx * 8, y - dy * 8)
            draw.polygon(
                at([(x, y), (back[0] - dy * 5, back[1] + dx * 5), (back[0] + dy * 5, back[1] - dx * 5)]), color
            )

    def write(text, x, y, color='#171717'):
        draw.multiline_text(
            at([(x, y)])[0], clip(text), fill=color, font=text_font, anchor='mm', align='center', spacing=7 * scale
        )

    for id, node in nodes.items():
        if id in boxes and node['type'] == 'group':
            color = color_value(node.get('color'))
            x, y = boxes[id][:2]
            draw.rounded_rectangle(
                [value for point in at([boxes[id][:2], boxes[id][2:]]) for value in point],
                radius=12 * scale,
                fill=f'{color}0d' if color else None,
                outline=color or '#d4d4d4',
                width=thick(1),
            )
            draw.text(at([(x + 4, y - 22)])[0], clip(node.get('label')), fill='#525252', font=text_font)

    for id, node in nodes.items():
        # Only a browser can draw a page or a preview: here it is a box with its title, like an unreadable image.
        if id not in boxes or node['type'] not in ('file', 'html'):
            continue
        x0, y0, x1, y1 = boxes[id]
        # Only the part in the frame: a close look at a large image would otherwise draw all of it that close.
        seen = max(x0, left), max(y0, top), min(x1, left + width), min(y1, top + height)
        if seen[0] >= seen[2] or seen[1] >= seen[3]:
            continue
        (px, py), (qx, qy) = at([seen[:2], seen[2:]])
        try:
            with Image.open(io.BytesIO(images[id]), formats=IMAGE_FORMATS) as picture:
                if picture.width * picture.height > MAX_IMAGE_PIXELS:
                    raise ValueError('Image too large')
                picture = ImageOps.exif_transpose(picture).convert('RGBA')
            across, down = picture.width / (x1 - x0), picture.height / (y1 - y0)
            part = ((seen[0] - x0) * across, (seen[1] - y0) * down, (seen[2] - x0) * across, (seen[3] - y0) * down)
            picture = picture.resize((max(1, round(qx - px)), max(1, round(qy - py))), box=part)
            image.paste(picture, (round(px), round(py)), picture)
        except (KeyError, OSError, ValueError, Image.DecompressionBombError):
            draw.rectangle((px, py, qx, qy), outline='#d4d4d4', width=thick(1))
            write(node.get('label') or ('HTML' if node['type'] == 'html' else node.get('name') or 'Image'), (x0 + x1) / 2, (y0 + y1) / 2)

    for id, (line, _) in lines.items():
        if is_outside(line, 10):
            continue
        edge = edges[id]
        color = color_value(edge.get('color')) or '#6b7280'
        stroke(line, color, 1.5, (6, 4) if edge.get('dashed') else None)
        if edge.get('toEnd', 'arrow') == 'arrow':
            tip(line, color)
        if edge.get('fromEnd') == 'arrow':
            tip(line[::-1], color)

    for id, node in nodes.items():
        if id not in boxes or node['type'] not in ('text', 'ref'):
            continue
        shape = node.get('shape') or 'rectangle'
        text = node.get('text') or ''
        if node['type'] == 'ref':
            state = refs.get(id) or {}
            shape = 'rectangle'
            kind = node['ref']['type'].capitalize() + (f' #{state["number"]}' if state.get('number') else '')
            details = ' · '.join(part for part in (state.get('status'), state.get('assignee')) if part)
            text = '\n'.join(part for part in (kind, state.get('title') or 'Not available', details) if part)
        color = color_value(node.get('color'))
        x0, y0, x1, y1 = boxes[id]
        if is_outside([(x0, y0), (x1, y1)]):
            continue
        x, y = (x0 + x1) / 2, (y0 + y1) / 2
        if shape == 'lifeline':
            stroke([(x, y0 + SEQUENCE_ROW), (x, y1)], '#a3a3a3', 1, (3, 3))
            y1 = y0 + SEQUENCE_ROW
            y = (y0 + y1) / 2
        corners = [value for point in at([(x0, y0), (x1, y1)]) for value in point]

        if shape in OUTLINES:
            outline = [(x0 + px * (x1 - x0) / 100, y0 + py * (y1 - y0) / 100) for px, py in OUTLINES[shape]]
            draw.polygon(at(outline), fill=f'{color}14' if color else 'white')
            stroke([*outline, outline[0]], color or '#d4d4d4', 1)
            if shape == 'cylinder':
                rim = [(x0 + px * (x1 - x0) / 100, y0 + py * (y1 - y0) / 100) for px, py in _arc(12, -1, 0, 100)]
                stroke(rim, color or '#d4d4d4', 1)
            # The text keeps clear of the rim, the tail and the cloud's top.
            y += {'cylinder': 4, 'speech': -10, 'cloud': 4}.get(shape, 0)
        elif shape == 'person':
            ink_color = color or '#171717'
            head = at([(x - 5, y0 + 5), (x + 5, y0 + 15)])
            draw.ellipse([value for point in head for value in point], outline=ink_color, width=thick(1.5))
            shoulders = _curve((x - 9, y0 + 27), (x - 9, y0 + 12), (x + 9, y0 + 12), (x + 9, y0 + 27))
            stroke(shoulders, ink_color, 1.5)
            y = y0 + 46
        elif shape != 'none':
            if shape == 'sticky':
                color = color or COLOR_VALUES['3']
            fill = f'{color}{"2e" if shape == "sticky" else "14"}' if color else 'white'
            border = {'fill': fill, 'outline': color or '#d4d4d4', 'width': thick(1)}
            if shape == 'ellipse':
                draw.ellipse(corners, **border)
            else:
                radius = min(x1 - x0, y1 - y0) / 2 if shape == 'pill' else 8
                draw.rounded_rectangle(corners, radius=radius * scale, **border)
        write(text, x, y)

    # Highlighters of one color share a mask, so a stroke crossing itself stays see-through.
    highlights = {}
    for id, line in ((id, line) for id, strokes in ink.items() for line in strokes):
        node = nodes[id]
        color = color_value(node.get('color')) or '#262626'
        size = node.get('strokeWidth') or INK_WIDTH[node.get('tool') or 'pen']
        if is_outside(line, size + 10):
            continue
        if node.get('tool') == 'highlighter':
            highlights.setdefault(color, []).append((line, size))
            continue
        stroke(line, color, size, (size * 4, size * 3) if node.get('dashed') else None)
        if node.get('toEnd') == 'arrow':
            tip(line, color)
    for color, highlighted in highlights.items():
        mask = Image.new('L', image.size)
        mask_draw = ImageDraw.Draw(mask)
        for line, size in highlighted:
            stroke(line, round(255 * 0.35), size, target=mask_draw)
        image.paste(color, (0, 0, *image.size), mask)

    for id, (_, (x, y)) in lines.items():
        if label := clip(edges[id].get('label')):
            place = at([(x, y)])[0]
            x0, y0, x1, y1 = draw.multiline_textbbox(place, label, font=label_font, anchor='mm')
            draw.rectangle((x0 - 4 * scale, y0 - 2 * scale, x1 + 4 * scale, y1 + 2 * scale), fill='#ffffffe6')
            draw.multiline_text(place, label, fill='#404040', font=label_font, anchor='mm', align='center')

    buffer = io.BytesIO()
    image.save(buffer, 'PNG')
    return f'data:image/png;base64,{base64.b64encode(buffer.getvalue()).decode()}'
