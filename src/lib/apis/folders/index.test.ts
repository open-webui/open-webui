import { afterEach, describe, expect, it, vi } from 'vitest';
import { getFolderNotes } from './index';

describe('getFolderNotes', () => {
	afterEach(() => {
		vi.unstubAllGlobals();
		vi.restoreAllMocks();
	});

	it('rejects with a readable error when the request fails without details', async () => {
		vi.spyOn(console, 'error').mockImplementation(() => {});
		vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')));

		await expect(getFolderNotes('token', 'folder-id')).rejects.toBe(
			'Failed to load folder notes. Please try again.'
		);
	});
});
