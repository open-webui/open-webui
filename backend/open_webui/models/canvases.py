import asyncio
import time
import uuid

from open_webui.internal.db import Base, get_async_db_context
from open_webui.models.access_grants import AccessGrantModel, AccessGrants
from open_webui.models.comments import delete_resource_comments
from open_webui.models.notifications import emit_changes
from open_webui.models.pins import delete_resource_pins
from open_webui.models.tags import delete_resource_tags
from open_webui.models.users import User, UserModel, UserResponse
from open_webui.utils.misc import limit_search_terms
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import JSON, BigInteger, Column, Index, Text, and_, delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer

# The live document's shared maps: elements keyed by id, so edits to different elements merge.
CANVAS_MAPS = ('nodes', 'edges', 'selection')
MAX_PREVIEW_ELEMENTS = 2_000


def normalize_canvas_data(data: dict | None) -> dict:
    """The canvas maps, with the text search reads: node text and labels, edge labels."""
    data = data if isinstance(data, dict) else {}
    canvas = {key: data[key] if isinstance(data.get(key), dict) else {} for key in CANVAS_MAPS}
    words = [
        element.get(field)
        for key in ('nodes', 'edges')
        for element in canvas[key].values()
        if isinstance(element, dict)
        for field in ('text', 'label')
        if isinstance(element.get(field), str)
    ]
    canvas['search_text'] = '\n'.join(word for word in words if word.strip())
    canvas['preview'] = canvas_preview(canvas['nodes'], canvas['edges'])
    return canvas


def strokes_of(node: dict) -> list[list]:
    """A drawing's strokes; a line, and a drawing from before drawings held several, has its one in points."""
    strokes = node.get('strokes') if node.get('strokes') is not None else [node.get('points')]
    return [stroke for stroke in strokes if isinstance(stroke, list)] if isinstance(strokes, list) else []


def canvas_preview(nodes: dict, edges: dict) -> dict:
    """What a list tile draws: boxes by position, size and color, arrows from center to center, strokes as lines."""

    def number(value):
        return isinstance(value, (int, float)) and not isinstance(value, bool)

    boxes, lines = [], []
    centers = {}
    for id, node in nodes.items():
        if not isinstance(node, dict) or not (number(node.get('x')) and number(node.get('y'))):
            continue
        x, y = round(node['x']), round(node['y'])
        if node.get('type') in ('drawing', 'line'):
            for stroke in strokes_of(node):
                points = [
                    [x + round(p[0]), y + round(p[1])]
                    for p in stroke[: -1 : len(stroke) // 16 + 1] + stroke[-1:]
                    if isinstance(p, list) and len(p) in (2, 3) and number(p[0]) and number(p[1])
                ]
                if len(points) > 1:
                    lines.append({'points': points, 'color': node.get('color')})
            continue
        if node.get('type') == 'point':
            centers[id] = [x, y]
            continue
        if not (number(node.get('width')) and number(node.get('height'))):
            continue
        width, height = round(node['width']), round(node['height'])
        centers[id] = [x + width // 2, y + height // 2]
        boxes.append(
            {
                'x': x,
                'y': y,
                'width': width,
                'height': height,
                'shape': 'group' if node.get('type') == 'group' else node.get('shape'),
                'color': node.get('color'),
            }
        )
    for edge in edges.values():
        if isinstance(edge, dict) and edge.get('fromNode') in centers and edge.get('toNode') in centers:
            lines.append({'points': [centers[edge['fromNode']], centers[edge['toNode']]], 'color': edge.get('color')})
    return {'boxes': boxes[:MAX_PREVIEW_ELEMENTS], 'lines': lines[:MAX_PREVIEW_ELEMENTS]}


class Canvas(Base):
    __tablename__ = 'canvas'

    id = Column(Text, primary_key=True, unique=True)
    user_id = Column(Text, nullable=False)

    title = Column(Text, nullable=False)
    data = Column(JSON, nullable=True)
    meta = Column(JSON, nullable=True)
    folder_id = Column(Text, nullable=True)

    created_at = Column(BigInteger, nullable=False)
    updated_at = Column(BigInteger, nullable=False)

    __table_args__ = (
        Index('ix_canvas_user_id', 'user_id'),
        Index('ix_canvas_folder_id', 'folder_id'),
    )


class CanvasModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    user_id: str

    title: str
    data: dict | None = None
    meta: dict | None = Field(default=None, exclude=True)
    folder_id: str | None = None

    access_grants: list[AccessGrantModel] = Field(default_factory=list)

    created_at: int  # timestamp in epoch nanoseconds
    updated_at: int  # timestamp in epoch nanoseconds


class CanvasForm(BaseModel):
    title: str
    data: dict | None = None
    folder_id: str | None = None
    access_grants: list[dict] | None = None


class CanvasUpdateForm(BaseModel):
    title: str | None = None
    data: dict | None = None


class CanvasUserResponse(CanvasModel):
    user: UserResponse | None = None


class CanvasListResponse(BaseModel):
    items: list[CanvasUserResponse]
    total: int


class CanvasTable:
    async def _to_model(
        self, canvas: Canvas, access_grants: list[AccessGrantModel] | None = None, db: AsyncSession | None = None
    ) -> CanvasModel:
        # Reading a deferred column as an attribute would load it.
        model = CanvasModel.model_validate(canvas.__dict__)
        model.access_grants = (
            access_grants
            if access_grants is not None
            else await AccessGrants.get_grants_by_resource('canvas', model.id, db=db)
        )
        return model

    def _has_permission(self, db, query, filter: dict, permission: str = 'read'):
        from open_webui.utils.access_control.folders import accessible_folder_ids

        user_id = filter.get('user_id')
        group_ids = filter.get('group_ids', [])
        if not user_id:
            return AccessGrants.has_permission_filter(
                db=db,
                query=query,
                DocumentModel=Canvas,
                filter=filter,
                resource_type='canvas',
                permission=permission,
            )

        def allowed(permission):
            return or_(
                AccessGrants.has_grant_expression(user_id, 'canvas', Canvas.id, permission, group_ids),
                and_(
                    Canvas.folder_id.is_not(None),
                    Canvas.folder_id.in_(accessible_folder_ids(user_id, group_ids, permission)),
                ),
            )

        if permission == 'read_only':
            return query.filter(Canvas.user_id != user_id, allowed('read'), ~allowed('write'))
        return query.filter(or_(Canvas.user_id == user_id, allowed(permission)))

    async def insert_new_canvas(
        self, user_id: str, form_data: CanvasForm, db: AsyncSession | None = None
    ) -> CanvasModel | None:
        async with get_async_db_context(db) as db:
            now = time.time_ns()
            canvas = Canvas(
                id=str(uuid.uuid4()),
                user_id=user_id,
                title=form_data.title,
                data=normalize_canvas_data(form_data.data),
                meta={},
                folder_id=form_data.folder_id,
                created_at=now,
                updated_at=now,
            )
            db.add(canvas)
            await db.commit()
            await AccessGrants.set_access_grants('canvas', canvas.id, form_data.access_grants, db=db)
            return await self._to_model(canvas, db=db)

    async def get_canvas_by_id(
        self, id: str, include_data: bool = True, db: AsyncSession | None = None
    ) -> CanvasModel | None:
        async with get_async_db_context(db) as db:
            stmt = select(Canvas).filter(Canvas.id == id).execution_options(populate_existing=True)
            if not include_data:
                stmt = stmt.options(defer(Canvas.data))
            result = await db.execute(stmt)
            canvas = result.scalars().first()
            return await self._to_model(canvas, db=db) if canvas else None

    async def search_canvases(
        self,
        user_id: str,
        filter: dict = {},
        skip: int = 0,
        limit: int | None = 60,
        db: AsyncSession | None = None,
    ) -> CanvasListResponse:
        async with get_async_db_context(db) as db:
            stmt = select(Canvas, User).outerjoin(User, User.id == Canvas.user_id)
            # Every word must match the title or the canvas text.
            for word in limit_search_terms((filter.get('query') or '')[:500].split()):
                stmt = stmt.filter(
                    or_(
                        Canvas.title.icontains(word, autoescape=True),
                        Canvas.data['search_text'].as_string().icontains(word, autoescape=True),
                    )
                )

            view_option = filter.get('view_option')
            if view_option == 'created':
                stmt = stmt.filter(Canvas.user_id == user_id)
            elif view_option == 'shared':
                stmt = stmt.filter(Canvas.user_id != user_id)

            if filter.get('owner_ids'):
                stmt = stmt.filter(Canvas.user_id.in_(filter['owner_ids']))

            if filter.get('folder_id'):
                from open_webui.utils.access_control.folders import resource_folder_filter

                stmt = stmt.filter(await resource_folder_filter(Canvas.folder_id, filter['folder_id'], user_id, db=db))

            stmt = self._has_permission(db, stmt, filter, permission=filter.get('permission') or 'read')

            order_by = {'name': Canvas.title, 'created_at': Canvas.created_at}.get(
                filter.get('order_by'), Canvas.updated_at
            )
            stmt = stmt.order_by(order_by.asc() if filter.get('direction') == 'asc' else order_by.desc(), Canvas.id)

            total = (await db.execute(select(func.count()).select_from(stmt.subquery()))).scalar()
            if skip:
                stmt = stmt.offset(skip)
            if limit:
                stmt = stmt.limit(limit)
            stmt = stmt.add_columns(Canvas.data['preview']).options(defer(Canvas.data), defer(Canvas.meta))
            rows = (await db.execute(stmt)).all()
            grants = await AccessGrants.get_grants_by_resources('canvas', [canvas.id for canvas, _, _ in rows], db=db)
            return CanvasListResponse(
                items=[
                    CanvasUserResponse(
                        **(await self._to_model(canvas, access_grants=grants.get(canvas.id, []), db=db)).model_dump(
                            exclude={'data'}
                        ),
                        data={'preview': preview},
                        user=UserResponse(**UserModel.model_validate(user).model_dump()) if user else None,
                    )
                    for canvas, user, preview in rows
                ],
                total=total,
            )

    async def get_owners(self, filter: dict, db: AsyncSession | None = None) -> list[dict]:
        """Who owns the canvases the list shows, for its owner filter."""
        async with get_async_db_context(db) as db:
            canvas_ids = self._has_permission(db, select(Canvas.id), filter, permission='read')
            result = await db.execute(
                select(User.id, User.name)
                .where(User.id.in_(select(Canvas.user_id).where(Canvas.id.in_(canvas_ids))))
                .order_by(func.lower(User.name))
            )
            return [dict(row) for row in result.mappings()]

    async def update_canvas_by_id(
        self,
        id: str,
        title: str | None = None,
        data: dict | None = None,
        meta: dict | None = None,
        db: AsyncSession | None = None,
    ) -> CanvasModel | None:
        async with get_async_db_context(db) as db:
            canvas = await db.get(Canvas, id, options=[defer(Canvas.data)])
            if not canvas:
                return None
            values = {'updated_at': max(time.time_ns(), canvas.updated_at + 1)}
            if title is not None:
                values['title'] = title
            if data is not None:
                values['data'] = await asyncio.to_thread(normalize_canvas_data, data)
            if meta is not None:
                values['meta'] = {**(canvas.meta or {}), **meta}
            await db.execute(update(Canvas).where(Canvas.id == id).values(**values))
            await db.commit()
            return await self.get_canvas_by_id(id, db=db)

    async def get_canvases_by_folder_id_and_user_id(
        self, folder_id: str, user_id: str, db: AsyncSession | None = None
    ) -> list[CanvasModel]:
        async with get_async_db_context(db) as db:
            result = await db.execute(
                select(Canvas)
                .options(defer(Canvas.data), defer(Canvas.meta))
                .filter_by(folder_id=folder_id, user_id=user_id)
            )
            return [await self._to_model(canvas, db=db) for canvas in result.scalars().all()]

    async def update_canvas_folder_id_by_id(
        self, id: str, folder_id: str | None, db: AsyncSession | None = None
    ) -> CanvasModel | None:
        async with get_async_db_context(db) as db:
            await db.execute(update(Canvas).filter_by(id=id).values(folder_id=folder_id))
            await db.commit()
            return await self.get_canvas_by_id(id, db=db)

    async def move_canvases_by_folder_id(
        self, folder_id: str, new_folder_id: str | None, db: AsyncSession | None = None
    ) -> None:
        async with get_async_db_context(db) as db:
            await db.execute(update(Canvas).filter_by(folder_id=folder_id).values(folder_id=new_folder_id))
            await db.commit()

    async def delete_canvas_by_id(self, id: str, db: AsyncSession | None = None) -> bool:
        async with get_async_db_context(db) as db:
            await AccessGrants.revoke_all_access('canvas', id, db=db)
            recipients = await delete_resource_comments('canvas', [id], db=db)
            await delete_resource_tags('canvas', [id], db)
            await delete_resource_pins('canvas', [id], db)
            await db.execute(delete(Canvas).filter(Canvas.id == id))
            await db.commit()
            await emit_changes(recipients)
            return True


Canvases = CanvasTable()
