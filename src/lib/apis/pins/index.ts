import { WEBUI_API_BASE_URL } from '$lib/constants';

export type PinType = 'folder' | 'note' | 'canvas' | 'artifact';

export type Pin = {
	resource_type: PinType;
	resource_id: string;
	title: string;
	/** A folder's emoji. */
	icon: string | null;
	created_at: number;
};

// What the user pinned and can still open, oldest first. Pinned chats come with the chats.
export const getPins = async (token: string): Promise<Pin[]> => {
	let error = null;

	const res = await fetch(`${WEBUI_API_BASE_URL}/pins/`, {
		method: 'GET',
		headers: {
			Accept: 'application/json',
			'Content-Type': 'application/json',
			...(token && { authorization: `Bearer ${token}` })
		}
	})
		.then(async (res) => {
			if (!res.ok) throw await res.json();
			return res.json();
		})
		.catch((err) => {
			error = err.detail;
			console.error(err);
			return null;
		});

	if (error) {
		throw error;
	}

	return res ?? [];
};

export const pinResource = async (token: string, type: PinType, id: string) => {
	let error = null;

	const res = await fetch(`${WEBUI_API_BASE_URL}/pins/`, {
		method: 'POST',
		headers: {
			Accept: 'application/json',
			'Content-Type': 'application/json',
			...(token && { authorization: `Bearer ${token}` })
		},
		body: JSON.stringify({ resource_type: type, resource_id: id })
	})
		.then(async (res) => {
			if (!res.ok) throw await res.json();
			return res.json();
		})
		.catch((err) => {
			error = err.detail;
			console.error(err);
			return null;
		});

	if (error) {
		throw error;
	}

	return res;
};

export const unpinResource = async (token: string, type: PinType, id: string) => {
	let error = null;

	const res = await fetch(`${WEBUI_API_BASE_URL}/pins/${type}/${id}`, {
		method: 'DELETE',
		headers: {
			Accept: 'application/json',
			'Content-Type': 'application/json',
			...(token && { authorization: `Bearer ${token}` })
		}
	})
		.then(async (res) => {
			if (!res.ok) throw await res.json();
			return res.json();
		})
		.catch((err) => {
			error = err.detail;
			console.error(err);
			return null;
		});

	if (error) {
		throw error;
	}

	return res;
};
