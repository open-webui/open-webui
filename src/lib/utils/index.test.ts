import { describe, expect, it } from 'vitest';
import { getImportOrigin } from './index';

describe('getImportOrigin', () => {
	it('accepts a single chat object', () => {
		expect(getImportOrigin({ id: 'x', mapping: {} })).toBe('openai');
		expect(getImportOrigin({ id: 'x' })).toBe('webui');
	});

	it('checks arrays of chats', () => {
		expect(getImportOrigin([{ id: 'x', mapping: {} }])).toBe('openai');
		expect(getImportOrigin([{ id: 'x' }])).toBe('webui');
	});
});
