import { WEBUI_API_BASE_URL } from '$lib/constants';

export type TeamRole = 'member' | 'owner';

// The lowest team role allowed for each action owners can open to members; unset means owners only.
export type TeamPermissions = Partial<
	Record<'manage_team' | 'manage_pins' | 'manage_members', TeamRole | null>
>;

export type Team = {
	id: string;
	parent_id: string | null;
	user_id: string;
	name: string;
	// A short key like OWUI, unique across teams: an uppercase letter, then up to 9 letters, digits or _.
	identifier: string | null;
	description: string | null;
	// Private teams are invite-only; public ones can be found and joined by anyone who can see the team above.
	is_private: boolean;
	permissions: TeamPermissions | null;
	data: Record<string, unknown> | null;
	meta: { icon?: string | null } | null;
	created_at: number;
	updated_at: number;
	// Archived teams are read-only and left out of team lists until restored.
	archived_at: number | null;
	archived_by: string | null;
	member_count: number;
	role: TeamRole | null;
};

export type TeamInfo = Pick<Team, 'id' | 'name' | 'meta'>;

export type TeamMember = {
	id: string;
	name: string;
	email: string;
	role: TeamRole;
	archived_at: number | null;
};

export type TeamItem = {
	id: string;
	name: string;
	icon?: string | null;
	profile_image_url?: string | null;
	command?: string;
};

export type TeamItemType = 'folder' | 'model' | 'knowledge' | 'prompt' | 'tool' | 'skill';

export type TeamPin = { type: TeamItemType; id: string };

// What is shared with a team, by type, plus its owners' pins (in order) and its sub-teams.
export type TeamItems = Record<TeamItemType, TeamItem[]> & {
	pinned: (TeamItem & { type: TeamItemType })[];
	team: Pick<Team, 'id' | 'name' | 'meta' | 'member_count'>[];
};

// Throws the server's `detail`, as the other API clients do, so callers can toast it.
async function request<T>(token: string, path: string, method = 'GET', body?: object): Promise<T> {
	const res = await fetch(`${WEBUI_API_BASE_URL}/teams${path}`, {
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

// Your active teams, or only your archived ones.
export const getTeams = (token: string, archived = false) =>
	request<Team[]>(token, archived ? '/?archived=true' : '/');

// Every team, archived ones too, for the admin Teams page.
export const getAllTeams = (token: string) => request<Team[]>(token, '/all');

// Teams the user can see but isn't in, to browse and join.
export const getJoinableTeams = (token: string) => request<Team[]>(token, '/joinable');

export const joinTeamById = (token: string, id: string) =>
	request<Team>(token, `/id/${id}/join`, 'POST');

export const createNewTeam = (
	token: string,
	team: {
		name: string;
		identifier?: string | null;
		description?: string | null;
		parent_id?: string | null;
		is_private?: boolean;
		permissions?: TeamPermissions;
		data?: Team['data'];
		meta?: Team['meta'];
	}
) => request<Team>(token, '/create', 'POST', team);

export const getTeamById = (token: string, id: string) =>
	request<Team>(token, `/id/${encodeURIComponent(id)}`);

export const getTeamInfoById = (token: string, id: string) =>
	request<TeamInfo>(token, `/id/${id}/info`);

export const getTeamMembers = (token: string, id: string, query = '', page = 1) =>
	request<{ items: TeamMember[]; total: number }>(
		token,
		`/id/${id}/members?${new URLSearchParams({ query, page: String(page) })}`
	);

export const getTeamItems = (token: string, id: string) =>
	request<TeamItems>(token, `/id/${id}/items`);

export const updateTeamById = (
	token: string,
	id: string,
	team: {
		name: string;
		identifier?: string | null;
		description?: string | null;
		parent_id?: string | null;
		is_private?: boolean;
		permissions?: TeamPermissions;
		data?: Team['data'];
		meta?: Team['meta'];
	}
) => request<Team>(token, `/id/${id}/update`, 'POST', team);

export const addTeamMembers = (token: string, id: string, userIds: string[]) =>
	request<Team>(token, `/id/${id}/members/add`, 'POST', { user_ids: userIds });

export const removeTeamMembers = (token: string, id: string, userIds: string[]) =>
	request<Team>(token, `/id/${id}/members/remove`, 'POST', { user_ids: userIds });

export const setTeamMemberRole = (token: string, id: string, userIds: string[], role: TeamRole) =>
	request<Team>(token, `/id/${id}/members/role`, 'POST', { user_ids: userIds, role });

export const archiveTeamById = (token: string, id: string) =>
	request<Team>(token, `/id/${id}/archive`, 'POST');

export const restoreTeamById = (token: string, id: string) =>
	request<Team>(token, `/id/${id}/restore`, 'POST');

export const deleteTeamById = (token: string, id: string) =>
	request<boolean>(token, `/id/${id}/delete`, 'DELETE');
