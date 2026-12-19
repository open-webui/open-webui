import { tick } from 'svelte';
import { get, writable } from 'svelte/store';

type Resizing = {
	/** The smallest size the panel can be given. */
	min: () => { width: number; height: number };
	/** Where the size and place are kept in localStorage, so that the panel opens there next time. */
	storageKey: string;
};

type Size = { width?: number; height?: number };
type Point = { x: number; y: number };

const loadLayout = (key: string): Size & Partial<Point> => {
	try {
		const saved = JSON.parse(localStorage.getItem(key) ?? '{}');
		return Object.fromEntries(Object.entries(saved).filter(([, value]) => Number.isFinite(value)));
	} catch {
		return {};
	}
};

/**
 * A panel above the page that moves by dragging its handle, or with the arrow keys on it.
 * With `resizing`, it also resizes from its edges, or with Shift and the arrow keys.
 */
export const createFloatingPanel = (sideMargin = () => 12, resizing?: Resizing) => {
	const top = 12;
	const bottom = 24;
	const saved = resizing ? loadLayout(resizing.storageKey) : {};
	const position = writable<Point | null>(null);
	const size = writable<Size>({ width: saved.width, height: saved.height });
	// Where the panel was last put. It is shown as near to this as the screen allows, and goes
	// back there when there is room again. Until it is moved, its own styles place it.
	let place: Point | null =
		saved.x !== undefined && saved.y !== undefined ? { x: saved.x, y: saved.y } : null;
	let panel: HTMLElement | undefined;
	let dragged = false;

	// A resizable panel changes width around its inline end, so `place` holds that edge.
	const anchor = (width: number) =>
		resizing && panel && getComputedStyle(panel).direction !== 'rtl' ? width : 0;

	const clamp = ({ x, y }: Point) => {
		const { width, height } = panel!.getBoundingClientRect();
		const margin = sideMargin();
		return {
			x: Math.max(margin, Math.min(x, window.innerWidth - width - margin)),
			y: Math.max(top, Math.min(y, window.innerHeight - height - bottom))
		};
	};
	const moveTo = (x: number, y: number) => {
		if (!panel) return;
		const next = clamp({ x, y });
		place = { x: next.x + anchor(panel.getBoundingClientRect().width), y: next.y };
		position.set(next);
	};
	const keepOnScreen = () => {
		if (!place || !panel) return;
		const x = place.x - anchor(panel.getBoundingClientRect().width);
		position.set(clamp({ x, y: place.y }));
	};
	const save = () => {
		if (!resizing) return;
		try {
			localStorage.setItem(resizing.storageKey, JSON.stringify({ ...get(size), ...place }));
		} catch {
			// Without storage, the layout lasts until the panel closes.
		}
	};

	/** Sets one or both dimensions. A dimension left out keeps following the content. */
	const resizeTo = (width?: number, height?: number) => {
		if (!resizing) return;
		const min = resizing.min();
		const fit = (value: number, least: number, most: number) =>
			Math.round(Math.max(Math.min(least, most), Math.min(value, most)));
		size.update((current) => ({
			width:
				width === undefined
					? current.width
					: fit(width, min.width, window.innerWidth - 2 * sideMargin()),
			height:
				height === undefined
					? current.height
					: fit(height, min.height, window.innerHeight - top - bottom)
		}));
	};

	/** Follows a pointer from the press that starts on `node`. `begin` returns the move handler. */
	const followPointer = (
		node: HTMLElement,
		begin: () => ((dx: number, dy: number) => void) | undefined
	) => {
		let drag: {
			pointerId: number;
			startX: number;
			startY: number;
			move: (dx: number, dy: number) => void;
		} | null = null;
		const start = (event: PointerEvent) => {
			const move = event.button === 0 ? begin() : undefined;
			if (!move) return;
			dragged = false;
			drag = { pointerId: event.pointerId, startX: event.clientX, startY: event.clientY, move };
			window.addEventListener('pointermove', follow);
			window.addEventListener('pointerup', end);
			window.addEventListener('pointercancel', end);
		};
		const follow = (event: PointerEvent) => {
			if (!drag || event.pointerId !== drag.pointerId) return;
			const dx = event.clientX - drag.startX;
			const dy = event.clientY - drag.startY;
			if (!dragged) {
				if (Math.hypot(dx, dy) < 5) return;
				dragged = true;
				// Not before it is a drag: a captured press never clicks the buttons inside the node.
				node.setPointerCapture(event.pointerId);
			}
			drag.move(dx, dy);
		};
		const stop = () => {
			drag = null;
			window.removeEventListener('pointermove', follow);
			window.removeEventListener('pointerup', end);
			window.removeEventListener('pointercancel', end);
		};
		const end = (event: PointerEvent) => {
			if (event.pointerId !== drag?.pointerId) return;
			stop();
			if (dragged) save();
			if (event.type === 'pointercancel') dragged = false;
			if (node.hasPointerCapture(event.pointerId)) node.releasePointerCapture(event.pointerId);
		};
		node.addEventListener('pointerdown', start);
		return () => {
			node.removeEventListener('pointerdown', start);
			stop();
		};
	};

	const beginMove = () => {
		if (!panel) return;
		const { left, top } = panel.getBoundingClientRect();
		return (dx: number, dy: number) => moveTo(left + dx, top + dy);
	};
	const beginResize = (edges: string) => () => {
		if (!panel) return;
		const start = panel.getBoundingClientRect();
		const west = edges.includes('w');
		const north = edges.includes('n');
		const horizontal = west || edges.includes('e');
		const vertical = north || edges.includes('s');
		return async (dx: number, dy: number) => {
			const margin = sideMargin();
			// The dragged edge stops at the screen's edge, so the opposite one never has to move.
			const width = west
				? Math.min(start.width - dx, start.right - margin)
				: Math.min(start.width + dx, window.innerWidth - margin - start.left);
			const height = north
				? Math.min(start.height - dy, start.bottom - top)
				: Math.min(start.height + dy, window.innerHeight - bottom - start.top);
			resizeTo(horizontal ? width : undefined, vertical ? height : undefined);
			await tick();
			if (!panel) return;
			const now = panel.getBoundingClientRect();
			moveTo(
				west ? start.right - now.width : start.left,
				north ? start.bottom - now.height : start.top
			);
		};
	};
	const moveWithKeyboard = async (event: KeyboardEvent) => {
		const directions: Record<string, [number, number] | undefined> = {
			ArrowLeft: [-1, 0],
			ArrowRight: [1, 0],
			ArrowUp: [0, -1],
			ArrowDown: [0, 1]
		};
		const direction = directions[event.key];
		if (!direction || !panel) return;
		event.preventDefault();
		event.stopPropagation();
		const { left, top, width, height } = panel.getBoundingClientRect();
		const [x, y] = [direction[0] * 16, direction[1] * 16];
		if (resizing && event.shiftKey) {
			resizeTo(x ? width + x : undefined, y ? height + y : undefined);
			await tick();
			if (place) moveTo(left, top);
		} else {
			moveTo(left + x, top + y);
		}
		save();
	};

	return {
		position,
		/** The size chosen by resizing. A dimension that was never resized is left out. */
		size,
		/** Action for the panel: moves it to the body and keeps it on screen. */
		floating: (node: HTMLElement) => {
			panel = node;
			document.body.appendChild(node);
			keepOnScreen();
			const observer = new ResizeObserver(keepOnScreen);
			observer.observe(node);
			window.addEventListener('resize', keepOnScreen);
			return {
				destroy: () => {
					observer.disconnect();
					window.removeEventListener('resize', keepOnScreen);
					node.remove();
					panel = undefined;
				}
			};
		},
		/** Action for the element that moves the panel. It can hold buttons, which still click. */
		dragHandle: (node: HTMLElement, enabled = true) => {
			const stopFollowing = followPointer(node, () => (enabled ? beginMove() : undefined));
			const onKeydown = (event: KeyboardEvent) => {
				if (enabled) moveWithKeyboard(event);
			};
			node.addEventListener('keydown', onKeydown);
			return {
				update: (value = true) => {
					enabled = value;
				},
				destroy: () => {
					stopFollowing();
					node.removeEventListener('keydown', onKeydown);
				}
			};
		},
		/** Action for an element that resizes the panel from the given edges, such as 'n' or 'se'. */
		resizeHandle: (node: HTMLElement, edges: string) => ({
			destroy: followPointer(node, beginResize(edges))
		}),
		/** Whether the click being handled ended a drag. */
		endedDrag: () => {
			const result = dragged;
			dragged = false;
			return result;
		}
	};
};
