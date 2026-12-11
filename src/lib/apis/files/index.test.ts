import { describe, expect, it, vi } from 'vitest';

vi.mock('$lib/constants', () => ({
	WEBUI_API_BASE_URL: 'http://localhost/api/v1'
}));

vi.mock('$lib/stores', () => ({
	socket: {
		subscribe: (run: (val: unknown) => void) => {
			run(null);
			return () => {};
		}
	}
}));

import { uploadFile } from './index';

describe('uploadFile', () => {
	it('sets res.error when file processing fails with an empty error message', async () => {
		const fetchMock = vi
			.fn()
			.mockResolvedValueOnce({
				ok: true,
				json: async () => ({
					id: 'file-1',
					data: { status: 'pending' }
				})
			})
			.mockResolvedValueOnce({
				ok: true,
				json: async () => ({
					status: 'failed',
					error: ''
				})
			});

		vi.stubGlobal('fetch', fetchMock);

		const file = new File(['hello'], 'test.txt', { type: 'text/plain' });
		const result = await uploadFile('token-123', file, null, true, true);

		expect(result.error).toBeTruthy();
		vi.unstubAllGlobals();
	});
});
