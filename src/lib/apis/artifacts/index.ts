import { WEBUI_API_BASE_URL } from '$lib/constants';

export type ArtifactTool = {
	// "connector.tool", as the page calls it.
	name: string;
	// Its connector says it changes nothing.
	read_only: boolean;
};

export type Artifact = {
	id: string;
	user_id: string;
	title: string;
	data: {
		files?: { path: string; size: number; content_type: string; hash: string }[];
		tools?: ArtifactTool[];
	};
	version_id: string;
	// The picture the list shows, and the version it is of.
	meta: { preview?: { version_id: string } } | null;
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

export type ArtifactHistoryEntry = {
	id: string;
	artifact_id: string;
	parent_id: string | null;
	user_id: string;
	commit_message: string | null;
	created_at: number;
	user: { name: string } | null;
};

export type ArtifactView = {
	path: string;
	// The page may call tools, so it reaches nothing but its own files.
	closed: boolean;
	tools: ArtifactTool[];
	version_id: string;
	approved: boolean;
	state: Record<string, unknown>;
};

// Throws the server's `detail`, as the other API clients do, so callers can toast it.
async function request<T>(token: string, path: string, method = 'GET', body?: object): Promise<T> {
	const res = await fetch(`${WEBUI_API_BASE_URL}/artifacts${path}`, {
		method,
		headers: {
			Accept: 'application/json',
			// The browser names a form's own type.
			...(!(body instanceof FormData) && { 'Content-Type': 'application/json' }),
			...(token && { authorization: `Bearer ${token}` })
		},
		...(body ? { body: body instanceof FormData ? body : JSON.stringify(body) } : {})
	});
	const json = await res.json().catch(() => null);
	if (!res.ok) {
		console.error(json);
		if (json?.detail?.code === 'version_conflict')
			throw 'Someone changed this artifact. Try again.';
		throw typeof json?.detail === 'string' ? json.detail : `${res.status}`;
	}
	return json;
}

export type ArtifactQuery = {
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

export const searchArtifacts = (token: string, options: ArtifactQuery = {}) => {
	const params = new URLSearchParams();
	for (const [key, value] of Object.entries(options)) {
		if (Array.isArray(value)) value.forEach((item) => params.append(key, item));
		else if (value !== undefined && value !== null && value !== '') params.set(key, String(value));
	}
	return request<{ items: Artifact[]; total: number }>(token, `/search?${params}`);
};

export const getArtifactOwners = (token: string) =>
	request<{ id: string; name: string }[]>(token, '/owners');

export const createArtifact = (
	token: string,
	artifact: { title: string; operations: object[]; tools?: string[]; folder_id?: string }
) => request<Artifact>(token, '/create', 'POST', artifact);

export const getArtifactById = async (token: string, id: string) => {
	// An address bar supplies this one.
	if (!/^[a-f0-9-]{36}$/i.test(id)) throw 'Not found';
	return request<Artifact>(token, `/${encodeURIComponent(id)}`);
};

export const updateArtifactTitle = (
	token: string,
	id: string,
	title: string,
	expectedVersionId: string
) =>
	request<Artifact>(token, `/${encodeURIComponent(id)}/update`, 'POST', {
		title,
		expected_version_id: expectedVersionId
	});

export const updateArtifactAccessGrants = (
	token: string,
	id: string,
	accessGrants: Artifact['access_grants']
) =>
	request<Artifact>(token, `/${encodeURIComponent(id)}/access/update`, 'POST', {
		access_grants: accessGrants
	});

export const updateArtifactFolderId = (token: string, id: string, folderId: string | null) =>
	request<Artifact>(token, `/${encodeURIComponent(id)}/folder`, 'POST', { folder_id: folderId });

export const deleteArtifactById = (token: string, id: string) =>
	request<boolean>(token, `/${encodeURIComponent(id)}/delete`, 'DELETE');

export const viewArtifact = (token: string, id: string, versionId?: string) =>
	request<ArtifactView>(token, `/${encodeURIComponent(id)}/view`, 'POST', {
		// The page's policy names its own address, which the server can't be sure of behind a proxy.
		origin: new URL(WEBUI_API_BASE_URL, window.location.href).origin,
		version_id: versionId
	});

export const getArtifactPreviewUrl = (artifact: Artifact) =>
	artifact.meta?.preview
		? `${WEBUI_API_BASE_URL}/artifacts/${encodeURIComponent(artifact.id)}/preview?version=${encodeURIComponent(artifact.meta.preview.version_id)}`
		: null;

export const updateArtifactPreview = (
	token: string,
	id: string,
	versionId: string,
	image: Blob
) => {
	const form = new FormData();
	form.append('version_id', versionId);
	form.append('file', image, 'preview.png');
	return request<boolean>(token, `/${encodeURIComponent(id)}/preview`, 'POST', form);
};

export const getArtifactState = (token: string, id: string) =>
	request<Record<string, unknown>>(token, `/${encodeURIComponent(id)}/state`);

export const updateArtifactState = (
	token: string,
	id: string,
	changes: Record<string, unknown>,
	clientId: string
) =>
	request<boolean>(token, `/${encodeURIComponent(id)}/state/update`, 'POST', {
		changes,
		client_id: clientId
	});

export const callArtifactTool = (
	token: string,
	id: string,
	name: string,
	args: Record<string, unknown>
) =>
	request<{ result: unknown }>(token, `/${encodeURIComponent(id)}/call`, 'POST', {
		name,
		arguments: args
	});

export const getArtifactHistory = (token: string, id: string, page = 1) =>
	request<ArtifactHistoryEntry[]>(token, `/${encodeURIComponent(id)}/history?page=${page}`);

export const getArtifactHistoryEntry = (token: string, id: string, historyId: string) =>
	request<ArtifactHistoryEntry>(
		token,
		`/${encodeURIComponent(id)}/history/${encodeURIComponent(historyId)}`
	);

export const deleteArtifactHistoryVersion = (token: string, id: string, historyId: string) =>
	request<boolean>(
		token,
		`/${encodeURIComponent(id)}/history/${encodeURIComponent(historyId)}`,
		'DELETE'
	);

export const setArtifactVersion = (
	token: string,
	id: string,
	versionId: string,
	expectedVersionId: string
) =>
	request<Artifact>(token, `/${encodeURIComponent(id)}/update/version`, 'POST', {
		version_id: versionId,
		expected_version_id: expectedVersionId
	});
