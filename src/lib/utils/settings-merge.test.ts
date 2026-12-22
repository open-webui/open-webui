import { describe, expect, it } from 'vitest';
import { isBlankImageCompressionSize, mergeUiSettings } from './settings-merge';

describe('mergeUiSettings imageCompressionSize', () => {
	it('does not let a stored blank size override the admin default', () => {
		expect(
			mergeUiSettings(
				{ imageCompression: true, imageCompressionSize: { width: 2048, height: 2048 } },
				{ imageCompressionSize: { width: '', height: '' } }
			)
		).toEqual({
			imageCompression: true,
			imageCompressionSize: { width: 2048, height: 2048 }
		});
	});

	it('inherits the blank dimension of a partially set size', () => {
		expect(
			mergeUiSettings(
				{ imageCompressionSize: { width: 2048, height: 2048 } },
				{ imageCompressionSize: { width: 1024, height: '' } }
			)
		).toEqual({ imageCompressionSize: { width: 1024, height: 2048 } });
	});

	it('keeps a fully set personal size', () => {
		expect(
			mergeUiSettings(
				{ imageCompressionSize: { width: 2048, height: 2048 } },
				{ imageCompressionSize: { width: 1024, height: 768 } }
			)
		).toEqual({ imageCompressionSize: { width: 1024, height: 768 } });
	});

	it('drops a blank size when there is no admin default', () => {
		expect(mergeUiSettings({}, { imageCompressionSize: { width: '', height: '' } })).toEqual({});
		expect(mergeUiSettings({}, { imageCompressionSize: null })).toEqual({});
	});

	it('leaves other empty-string settings unchanged', () => {
		expect(
			mergeUiSettings({ landingPageMode: 'chat' }, { landingPageMode: '', fontFamily: null })
		).toEqual({ landingPageMode: '', fontFamily: null });
	});
});

describe('isBlankImageCompressionSize', () => {
	it('recognises blank and set sizes', () => {
		expect(isBlankImageCompressionSize({ width: '', height: '' })).toBe(true);
		expect(isBlankImageCompressionSize({ width: null, height: undefined })).toBe(true);
		expect(isBlankImageCompressionSize({ width: 1024, height: '' })).toBe(false);
		expect(isBlankImageCompressionSize(null)).toBe(false);
	});
});
