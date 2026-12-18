import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('$lib/constants', () => ({
	WEBUI_API_BASE_URL: '/api/v1'
}));

vi.mock('./sessionBinding', () => ({
	signBrowserChallenge: vi.fn()
}));

import { watchSession } from './session';

describe('watchSession cross-tab sync', () => {
	let listeners: Array<(event: { data: unknown }) => void> = [];
	const originalBroadcastChannel = globalThis.BroadcastChannel;
	const originalLocalStorage = globalThis.localStorage;
	const originalLocation = globalThis.location;

	const mockBroadcast = (data: unknown) => {
		for (const listener of listeners) {
			listener({ data });
		}
	};

	const setLocation = (href: string) => {
		const replace = vi.fn();
		const reload = vi.fn();
		Object.defineProperty(globalThis, 'location', {
			configurable: true,
			value: {
				href,
				replace,
				reload
			}
		});
		return { replace, reload };
	};

	beforeEach(() => {
		listeners = [];
		Object.defineProperty(globalThis, 'localStorage', {
			configurable: true,
			value: {
				removeItem: vi.fn(),
				getItem: vi.fn(),
				setItem: vi.fn()
			}
		});
		class MockBroadcastChannel {
			set onmessage(handler: ((event: { data: unknown }) => void) | null) {
				if (handler) listeners.push(handler);
			}
			postMessage = vi.fn();
			close = vi.fn();
		}
		Object.defineProperty(globalThis, 'BroadcastChannel', {
			configurable: true,
			value: MockBroadcastChannel
		});
	});

	afterEach(() => {
		Object.defineProperty(globalThis, 'BroadcastChannel', {
			configurable: true,
			value: originalBroadcastChannel
		});
		Object.defineProperty(globalThis, 'localStorage', {
			configurable: true,
			value: originalLocalStorage
		});
		Object.defineProperty(globalThis, 'location', {
			configurable: true,
			value: originalLocation
		});
	});

	it('redirects to /auth?state=logout on logout broadcast', () => {
		const { replace, reload } = setLocation('http://localhost:8080/c/123');
		const stop = watchSession();

		mockBroadcast('logout');

		expect(replace).toHaveBeenCalledWith('/auth?state=logout');
		expect(reload).not.toHaveBeenCalled();
		stop();
	});

	it('strips state=logout on /auth when another tab signs back in', () => {
		const { replace, reload } = setLocation('http://localhost:8080/auth?state=logout');
		const stop = watchSession();

		mockBroadcast('login');

		expect(replace).toHaveBeenCalledWith('http://localhost:8080/auth');
		expect(reload).not.toHaveBeenCalled();
		stop();
	});

	it('preserves other query params while stripping state=logout on /auth', () => {
		const { replace, reload } = setLocation(
			'http://localhost:8080/auth?state=logout&redirect=%2Fc%2F42'
		);
		const stop = watchSession();

		mockBroadcast('login');

		expect(replace).toHaveBeenCalledWith('http://localhost:8080/auth?redirect=%2Fc%2F42');
		expect(reload).not.toHaveBeenCalled();
		stop();
	});

	it('reloads normally on login broadcast when not on /auth?state=logout', () => {
		const { replace, reload } = setLocation('http://localhost:8080/auth');
		const stop = watchSession();

		mockBroadcast('login');

		expect(reload).toHaveBeenCalledTimes(1);
		expect(replace).not.toHaveBeenCalled();
		stop();
	});
});
