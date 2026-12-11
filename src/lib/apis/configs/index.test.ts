import { describe, expect, it, vi } from 'vitest';

vi.mock('$lib/constants', () => ({
	WEBUI_BASE_URL: 'http://localhost:8080',
	WEBUI_API_BASE_URL: 'http://localhost:8080/api/v1'
}));

import { initiateOAuthRedirect } from './index';

describe('initiateOAuthRedirect', () => {
	it('supports opening OAuth authorization in a new tab when target is _blank', () => {
		const sessionStorageMock = {
			setItem: vi.fn()
		};
		const openMock = vi.fn().mockReturnValue({});
		vi.stubGlobal('sessionStorage', sessionStorageMock);
		vi.stubGlobal('window', { open: openMock });

		const opened = initiateOAuthRedirect(
			{ id: 'tool-1', serverId: 'srv-1', authType: 'oauth_2.1' },
			{ target: '_blank' }
		);

		expect(opened).toBeTruthy();
		expect(openMock).toHaveBeenCalledWith(
			'http://localhost:8080/oauth/clients/oauth_2.1:srv-1/authorize',
			'_blank',
			'noopener,noreferrer'
		);

		vi.unstubAllGlobals();
	});
});
