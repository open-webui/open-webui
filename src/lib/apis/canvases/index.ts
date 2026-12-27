import { WEBUI_API_BASE_URL } from '$lib/constants';

export type CanvasStroke = ([number, number] | [number, number, number])[];

// Where on someone's machine a file came from. That person's canvas copies it again when it changes there.
export type CanvasSource = { machine: string; path: string; user: string; version?: string };

// Elements follow JSON Canvas (jsoncanvas.org) with our own fields: shapes, ink, refs and layout hints.
export type CanvasNode = {
	// A point is an arrow's free end.
	type: 'text' | 'group' | 'drawing' | 'line' | 'ref' | 'point' | 'file' | 'html';
	x?: number;
	y?: number;
	width?: number;
	height?: number;
	// A JSON Canvas preset: '1' red, '2' orange, '3' yellow, '4' green, '5' cyan, '6' purple; or a hex color.
	color?: string;
	text?: string;
	// A group's or an HTML node's title, or a file's name.
	label?: string;
	shape?:
		| 'rectangle'
		| 'ellipse'
		| 'pill'
		| 'diamond'
		| 'hexagon'
		| 'parallelogram'
		| 'cylinder'
		| 'speech'
		| 'cloud'
		| 'person'
		| 'sticky'
		| 'lifeline'
		| 'none';
	ref?: { type: 'task' | 'note' | 'chat' | 'user' | 'artifact'; id: string };
	// The id of a file, or of an HTML node's page.
	file?: string;
	// The file's own name, which says how to preview it. An image has none: it is drawn as it is.
	name?: string;
	source?: CanvasSource;
	// An HTML node's height is still to be fitted to its page.
	fit?: boolean;
	// A drawing's strokes, relative to x, y; the third number is how hard a pen pressed, from 0 to 1.
	strokes?: CanvasStroke[];
	// The one stroke of a line, or of a drawing from before drawings held several.
	points?: CanvasStroke;
	strokeWidth?: number;
	tool?: 'pen' | 'highlighter';
	// The element a drawing marks, and that element's box (x, y, width, height) when it was drawn: the drawing
	// follows it.
	on?: { id: string; box: number[] };
	dashed?: boolean;
	toEnd?: 'none' | 'arrow';
	// Set on nodes that still need a place; whoever has the canvas open lays them out.
	layout?: {
		batch: string;
		direction?: 'TB' | 'LR';
		members?: string[];
		sequence?: boolean;
		order?: number;
		messages?: number;
	};
	updated_by?: string;
	updated_at?: number;
};

export type CanvasEdge = {
	fromNode: string;
	toNode: string;
	fromSide?: 'top' | 'right' | 'bottom' | 'left';
	toSide?: 'top' | 'right' | 'bottom' | 'left';
	fromEnd?: 'none' | 'arrow';
	toEnd?: 'none' | 'arrow';
	color?: string;
	label?: string;
	dashed?: boolean;
	// A sequence diagram message: its row on the lifelines.
	order?: number;
	// Where the elbow's middle segment sits, as a share of the way from start to end; 0.5 when left out.
	bend?: number;
	// The path the layout found around other boxes, with its label's place. It holds while both boxes are
	// where they were when it was routed (x, y, width, height); once either moves, the arrow is an elbow again.
	route?: {
		points: [number, number][];
		label?: [number, number];
		from: number[];
		to: number[];
	};
	updated_by?: string;
	updated_at?: number;
};

// What a list tile draws: boxes and lines in canvas coordinates.
export type CanvasPreview = {
	boxes: {
		x: number;
		y: number;
		width: number;
		height: number;
		shape?: string | null;
		color?: string | null;
	}[];
	lines: { points: [number, number][]; color?: string | null }[];
};

export type CanvasData = {
	nodes: Record<string, CanvasNode>;
	edges: Record<string, CanvasEdge>;
	selection: Record<string, { ids: string[]; at: number }>;
	preview?: CanvasPreview;
};

export type Canvas = {
	id: string;
	user_id: string;
	title: string;
	data: CanvasData | null;
	meta: Record<string, unknown> | null;
	folder_id: string | null;
	access_grants: {
		id?: string;
		principal_type: 'user' | 'group' | 'team' | 'anyone';
		principal_id: string;
		permission: 'read' | 'write';
	}[];
	created_at: number;
	updated_at: number;
	write_access?: boolean;
	user?: { id: string; name: string } | null;
};

export type CanvasRefState = {
	title?: string;
	number?: number;
	status?: string;
	assignee?: string | null;
	href?: string;
	unavailable?: boolean;
};

// Throws the server's `detail`, as the other API clients do, so callers can toast it.
async function request<T>(token: string, path: string, method = 'GET', body?: object): Promise<T> {
	const res = await fetch(`${WEBUI_API_BASE_URL}/canvases${path}`, {
		method,
		headers: {
			Accept: 'application/json',
			'Content-Type': 'application/json',
			...(token && { authorization: `Bearer ${token}` })
		},
		...(body ? { body: JSON.stringify(body) } : {})
	});
	const json = await res.json().catch(() => null);
	if (!res.ok) {
		console.error(json);
		throw json?.detail ?? `${res.status}`;
	}
	return json;
}

export type CanvasQuery = {
	query?: string;
	page?: number;
	view_option?: string;
	permission?: string;
	owner_ids?: string[];
	// 'none' means in no folder.
	folder_id?: string;
	order_by?: 'name' | 'updated_at' | 'created_at';
	direction?: 'asc' | 'desc';
};

export const searchCanvases = (token: string, options: CanvasQuery = {}) => {
	const params = new URLSearchParams();
	for (const [key, value] of Object.entries(options)) {
		if (Array.isArray(value)) value.forEach((item) => params.append(key, item));
		else if (value !== undefined && value !== null && value !== '') params.set(key, String(value));
	}
	return request<{ items: Canvas[]; total: number }>(token, `/search?${params}`);
};

export const getCanvasOwners = (token: string) =>
	request<{ id: string; name: string }[]>(token, '/owners');

export const createCanvas = (token: string, title: string, folderId?: string) =>
	request<Canvas>(token, '/create', 'POST', { title, folder_id: folderId });

export const getCanvasById = (token: string, id: string) =>
	request<Canvas>(token, `/${encodeURIComponent(id)}`);

export const getCanvasRefs = (token: string, id: string) =>
	request<Record<string, CanvasRefState>>(token, `/${id}/refs`);

export const updateCanvasTitle = (token: string, id: string, title: string) =>
	request<Canvas>(token, `/${id}/update`, 'POST', { title });

export const updateCanvasAccessGrants = (
	token: string,
	id: string,
	accessGrants: Canvas['access_grants']
) => request<Canvas>(token, `/${id}/access/update`, 'POST', { access_grants: accessGrants });

export const updateCanvasFolderId = (token: string, id: string, folderId: string | null) =>
	request<Canvas>(token, `/${id}/folder`, 'POST', { folder_id: folderId });

export const deleteCanvasById = (token: string, id: string) =>
	request<boolean>(token, `/${id}/delete`, 'DELETE');
