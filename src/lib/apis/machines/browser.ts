import { machineRequest, type MachineTarget } from './index';

export type BrowserSession = {
	id: string;
	token: string;
	url: string;
	title: string;
	mode: 'proxy' | 'chrome';
};

export const getBrowserSession = (target: MachineTarget, id: string) =>
	machineRequest<BrowserSession>(target, `/browser/sessions/${encodeURIComponent(id)}`);

export const createBrowserSession = (target: MachineTarget, url = '') =>
	machineRequest<BrowserSession>(target, '/browser/sessions', {
		method: 'POST',
		headers: { 'Content-Type': 'application/json' },
		body: JSON.stringify({ url })
	});

export const updateBrowserSession = (
	target: MachineTarget,
	id: string,
	fields: Partial<Pick<BrowserSession, 'url' | 'title' | 'mode'>> & {
		active?: boolean;
		chat_id?: string;
	}
) =>
	machineRequest<BrowserSession>(target, `/browser/sessions/${encodeURIComponent(id)}`, {
		method: 'PATCH',
		headers: { 'Content-Type': 'application/json' },
		body: JSON.stringify(fields)
	});

export const closeBrowserSession = (target: MachineTarget, id: string) =>
	machineRequest(target, `/browser/sessions/${encodeURIComponent(id)}`, {
		method: 'DELETE',
		keepalive: true
	});

export const browserViewUrl = (target: MachineTarget, session: BrowserSession) =>
	`${target.baseUrl.replace(/\/$/, '')}/browser/view/${encodeURIComponent(session.id)}/${encodeURIComponent(session.token)}`;
