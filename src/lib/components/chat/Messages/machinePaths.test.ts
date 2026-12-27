import { describe, expect, it } from 'vitest';
import { machinePathFromHref } from './machinePaths';

describe('machinePathFromHref', () => {
	it('opens absolute Unix file links', () => {
		expect(machinePathFromHref('/home/user/project/report.md')).toBe(
			'/home/user/project/report.md'
		);
	});

	it('decodes URL-encoded paths and removes line or column suffixes', () => {
		expect(machinePathFromHref('/home/user/project/report.md:12')).toBe(
			'/home/user/project/report.md'
		);
		expect(machinePathFromHref('/home/user/project/report.md:12:4')).toBe(
			'/home/user/project/report.md'
		);
		expect(machinePathFromHref('/home/user/project%20a/report.md:12')).toBe(
			'/home/user/project a/report.md'
		);
	});

	it('opens absolute Windows file links with line suffixes', () => {
		expect(machinePathFromHref('C:\\Users\\user\\project\\report.md:12')).toBe(
			'C:\\Users\\user\\project\\report.md'
		);
	});

	it('does not intercept web URLs, app routes, or non-file links', () => {
		expect(machinePathFromHref('https://example.com/report.md')).toBeNull();
		expect(machinePathFromHref('/c/123')).toBeNull();
		expect(machinePathFromHref('/home/user/report.md?download=1')).toBeNull();
		expect(machinePathFromHref('/home/user/report.md#section')).toBeNull();
	});

	it('rejects malformed percent encoding', () => {
		expect(machinePathFromHref('/home/user/%E0%A4%A')).toBeNull();
	});
});
