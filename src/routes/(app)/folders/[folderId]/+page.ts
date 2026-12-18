import { hasSession, getAccessToken, renewBrowserSession } from '$lib/stores/session';
import { redirect } from '@sveltejs/kit';
import { getFolderState, loadFolderDetails } from '$lib/stores/folderStates';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ params, url }) => {
	if (!hasSession() && !window.tether) await renewBrowserSession(window.fetch);
	if (!hasSession())
		redirect(303, `/auth?redirect=${encodeURIComponent(url.pathname + url.search)}`);
	try {
		// The chat shows the folder at once and refreshes it.
		const cached = Boolean(getFolderState(params.folderId).details);
		return { folder: await loadFolderDetails(getAccessToken(), params.folderId), cached };
	} catch (error) {
		redirect(303, `/?error=${encodeURIComponent(String(error))}`);
	}
};
