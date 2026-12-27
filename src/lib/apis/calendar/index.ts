import { WEBUI_API_BASE_URL } from '$lib/constants';

export type CalendarModel = {
	id: string;
	user_id: string;
	name: string;
	color: string | null;
	is_default: boolean;
	is_system: boolean;
	data: Record<string, any> | null;
	meta: Record<string, any> | null;
	access_grants: any[];
	// Set when listed: the owner, and whether the current user can change the calendar.
	user?: { id: string; name: string } | null;
	write_access?: boolean;
	created_at: number;
	updated_at: number;
};

export type CalendarEventAttendeeModel = {
	id: string;
	event_id: string;
	user_id: string;
	status: string;
	meta: Record<string, any> | null;
	created_at: number;
	updated_at: number;
};

export type CalendarEventModel = {
	id: string;
	calendar_id: string;
	user_id: string;
	title: string;
	description: string | null;
	start_at: number;
	end_at: number | null;
	all_day: boolean;
	rrule: string | null;
	color: string | null;
	location: string | null;
	data: Record<string, any> | null;
	meta: Record<string, any> | null;
	is_cancelled: boolean;
	attendees: CalendarEventAttendeeModel[];
	created_at: number;
	updated_at: number;
	// Set by expand_recurring_event for recurring instances
	instance_id?: string;
};

export type CalendarEventForm = {
	calendar_id: string;
	title: string;
	description?: string | null;
	start_at: number;
	end_at?: number;
	all_day?: boolean;
	rrule?: string | null;
	color?: string;
	location?: string | null;
	data?: Record<string, any>;
	meta?: Record<string, any>;
	attendees?: { user_id: string; status?: string }[];
};

export type CalendarForm = {
	name: string;
	color?: string;
	data?: Record<string, any>;
	meta?: Record<string, any>;
	access_grants?: { target_type: string; target_id: string; permission: string }[];
};

// Calendars

export const getCalendars = async (token: string): Promise<CalendarModel[]> => {
	let error = null;

	const res = await fetch(`${WEBUI_API_BASE_URL}/calendars/`, {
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

	return res;
};

export const createCalendar = async (token: string, form: CalendarForm): Promise<CalendarModel> => {
	let error = null;

	const res = await fetch(`${WEBUI_API_BASE_URL}/calendars/create`, {
		method: 'POST',
		headers: {
			Accept: 'application/json',
			'Content-Type': 'application/json',
			...(token && { authorization: `Bearer ${token}` })
		},
		body: JSON.stringify(form)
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

export const updateCalendar = async (
	token: string,
	calendarId: string,
	form: Partial<Omit<CalendarForm, 'access_grants'>>
): Promise<CalendarModel> => {
	let error = null;

	const res = await fetch(`${WEBUI_API_BASE_URL}/calendars/${calendarId}/update`, {
		method: 'POST',
		headers: {
			Accept: 'application/json',
			'Content-Type': 'application/json',
			...(token && { authorization: `Bearer ${token}` })
		},
		body: JSON.stringify({ ...form, access_grants: undefined })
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

export const deleteCalendar = async (token: string, calendarId: string): Promise<boolean> => {
	let error = null;

	const res = await fetch(`${WEBUI_API_BASE_URL}/calendars/${calendarId}/delete`, {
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

	return res?.status ?? false;
};

export const setDefaultCalendar = async (
	token: string,
	calendarId: string
): Promise<CalendarModel> => {
	let error = null;

	const res = await fetch(`${WEBUI_API_BASE_URL}/calendars/${calendarId}/default`, {
		method: 'POST',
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

// Events

export const getCalendarEvents = async (
	token: string,
	start: string,
	end: string,
	calendarIds?: string[]
): Promise<CalendarEventModel[]> => {
	let error = null;

	const params = new URLSearchParams();
	params.append('start', start);
	params.append('end', end);
	if (calendarIds && calendarIds.length > 0) {
		params.append('calendar_ids', calendarIds.join(','));
	}

	const res = await fetch(`${WEBUI_API_BASE_URL}/calendars/events?${params.toString()}`, {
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

	return res;
};

export const createCalendarEvent = async (
	token: string,
	form: CalendarEventForm
): Promise<CalendarEventModel> => {
	let error = null;

	const res = await fetch(`${WEBUI_API_BASE_URL}/calendars/events/create`, {
		method: 'POST',
		headers: {
			Accept: 'application/json',
			'Content-Type': 'application/json',
			...(token && { authorization: `Bearer ${token}` })
		},
		body: JSON.stringify(form)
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

export const getCalendarEventById = async (
	token: string,
	eventId: string
): Promise<CalendarEventModel> => {
	let error = null;

	const res = await fetch(`${WEBUI_API_BASE_URL}/calendars/events/${encodeURIComponent(eventId)}`, {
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

	return res;
};

export const updateCalendarEvent = async (
	token: string,
	eventId: string,
	form: Partial<CalendarEventForm>
): Promise<CalendarEventModel> => {
	let error = null;

	const res = await fetch(`${WEBUI_API_BASE_URL}/calendars/events/${eventId}/update`, {
		method: 'POST',
		headers: {
			Accept: 'application/json',
			'Content-Type': 'application/json',
			...(token && { authorization: `Bearer ${token}` })
		},
		body: JSON.stringify(form)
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

export const deleteCalendarEvent = async (token: string, eventId: string): Promise<boolean> => {
	let error = null;

	const res = await fetch(`${WEBUI_API_BASE_URL}/calendars/events/${eventId}/delete`, {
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

	return res?.status ?? false;
};

export const rsvpCalendarEvent = async (
	token: string,
	eventId: string,
	status: string
): Promise<{ status: boolean; rsvp: string }> => {
	let error = null;

	const res = await fetch(`${WEBUI_API_BASE_URL}/calendars/events/${eventId}/rsvp`, {
		method: 'POST',
		headers: {
			Accept: 'application/json',
			'Content-Type': 'application/json',
			...(token && { authorization: `Bearer ${token}` })
		},
		body: JSON.stringify({ status })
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

export const searchCalendarEvents = async (
	token: string,
	query: string | null,
	skip: number = 0,
	limit: number = 30
): Promise<{ items: CalendarEventModel[]; total: number }> => {
	let error = null;

	const params = new URLSearchParams();
	if (query) params.append('query', query);
	params.append('skip', skip.toString());
	params.append('limit', limit.toString());

	const res = await fetch(`${WEBUI_API_BASE_URL}/calendars/events/search?${params.toString()}`, {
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

	return res;
};

export const updateCalendarAccessGrants = async (
	token: string,
	id: string,
	accessGrants: any[]
) => {
	let error = null;

	const res = await fetch(`${WEBUI_API_BASE_URL}/calendars/${id}/access/update`, {
		method: 'POST',
		headers: {
			Accept: 'application/json',
			'Content-Type': 'application/json',
			...(token && { authorization: `Bearer ${token}` })
		},
		body: JSON.stringify({ access_grants: accessGrants })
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

// Subscribed and published calendars

export const subscribeCalendar = async (
	token: string,
	form: { url: string; name?: string; color?: string }
): Promise<CalendarModel> => {
	let error = null;

	const res = await fetch(`${WEBUI_API_BASE_URL}/calendars/subscribe`, {
		method: 'POST',
		headers: {
			Accept: 'application/json',
			'Content-Type': 'application/json',
			...(token && { authorization: `Bearer ${token}` })
		},
		body: JSON.stringify(form)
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

export type CalDAVCalendar = {
	url: string;
	name: string;
	color?: string | null;
	connected?: boolean;
};

export const discoverCalDAVCalendars = async (
	token: string,
	form: { url: string; username: string; password: string }
): Promise<CalDAVCalendar[]> => {
	let error = null;

	const res = await fetch(`${WEBUI_API_BASE_URL}/calendars/caldav/discover`, {
		method: 'POST',
		headers: {
			Accept: 'application/json',
			'Content-Type': 'application/json',
			...(token && { authorization: `Bearer ${token}` })
		},
		body: JSON.stringify(form)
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

export const connectCalDAVCalendars = async (
	token: string,
	form: { url: string; username: string; password: string; calendars: CalDAVCalendar[] }
): Promise<CalendarModel[]> => {
	let error = null;

	const res = await fetch(`${WEBUI_API_BASE_URL}/calendars/caldav/connect`, {
		method: 'POST',
		headers: {
			Accept: 'application/json',
			'Content-Type': 'application/json',
			...(token && { authorization: `Bearer ${token}` })
		},
		body: JSON.stringify(form)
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

export const updateCalDAVPassword = async (
	token: string,
	calendarId: string,
	password: string
): Promise<CalendarModel> => {
	let error = null;

	const res = await fetch(`${WEBUI_API_BASE_URL}/calendars/${calendarId}/password`, {
		method: 'POST',
		headers: {
			Accept: 'application/json',
			'Content-Type': 'application/json',
			...(token && { authorization: `Bearer ${token}` })
		},
		body: JSON.stringify({ password })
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

export const refreshCalendar = async (
	token: string,
	calendarId: string
): Promise<CalendarModel> => {
	let error = null;

	const res = await fetch(`${WEBUI_API_BASE_URL}/calendars/${calendarId}/refresh`, {
		method: 'POST',
		headers: {
			Accept: 'application/json',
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

export const importCalendarFile = async (
	token: string,
	calendarId: string,
	file: File
): Promise<{ count: number }> => {
	let error = null;

	const data = new FormData();
	data.append('file', file);

	const res = await fetch(`${WEBUI_API_BASE_URL}/calendars/${calendarId}/import`, {
		method: 'POST',
		headers: {
			Accept: 'application/json',
			...(token && { authorization: `Bearer ${token}` })
		},
		body: data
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

export const publishCalendar = async (
	token: string,
	calendarId: string
): Promise<CalendarModel> => {
	let error = null;

	const res = await fetch(`${WEBUI_API_BASE_URL}/calendars/${calendarId}/publish`, {
		method: 'POST',
		headers: {
			Accept: 'application/json',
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

export const unpublishCalendar = async (
	token: string,
	calendarId: string
): Promise<CalendarModel> => {
	let error = null;

	const res = await fetch(`${WEBUI_API_BASE_URL}/calendars/${calendarId}/publish`, {
		method: 'DELETE',
		headers: {
			Accept: 'application/json',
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

export const getPublishedCalendarUrl = (calendarId: string, publishToken: string): string =>
	new URL(
		`${WEBUI_API_BASE_URL}/calendars/${calendarId}/publish/${publishToken}.ics`,
		window.location.origin
	).href;
