<script lang="ts">
	import type i18nType from '$lib/i18n';
	import { getContext, onMount, tick } from 'svelte';

	const i18n: typeof i18nType = getContext('i18n');

	/** The viewer's image, already loaded: the canvas takes its natural size. */
	export let image: HTMLImageElement;
	/** Space is held: let the drag reach panzoom instead of drawing. */
	export let panning = false;

	export let tool: 'select' | 'pen' | 'arrow' | 'rect' | 'text' | 'eraser' = 'pen';
	export let color = '#ef4444';
	/** Read-only for the viewer: what Undo, Redo and Done can act on. */
	export let canUndo = false;
	export let canRedo = false;
	export let dirty = false;

	type Point = [number, number];
	type Mark =
		| { kind: 'pen'; color: string; width: number; points: Point[] }
		| { kind: 'arrow' | 'rect'; color: string; width: number; from: Point; to: Point }
		| { kind: 'text'; color: string; size: number; at: Point; text: string };

	let canvas: HTMLCanvasElement;
	let ctx: CanvasRenderingContext2D | null = null;

	let marks: Mark[] = [];
	let past: Mark[][] = [];
	let future: Mark[][] = [];

	let draft: Mark | null = null;
	let moving: { idx: number; from: Point; dx: number; dy: number } | null = null;
	let erasing = false;
	let passThrough = false;
	let pointers = 0;

	let textInput: HTMLInputElement;
	let textAt: Point | null = null;
	let textSize = 0;
	let textValue = '';

	$: canUndo = past.length > 0;
	$: canRedo = future.length > 0;
	$: dirty = marks.length > 0;

	// Canvas pixels per screen pixel, so marks look the same size at any zoom.
	const scale = () => canvas.width / canvas.getBoundingClientRect().width;

	const toCanvasPoint = (e: PointerEvent): Point => {
		const rect = canvas.getBoundingClientRect();
		return [
			((e.clientX - rect.left) * canvas.width) / rect.width,
			((e.clientY - rect.top) * canvas.height) / rect.height
		];
	};

	const translate = (mark: Mark, dx: number, dy: number): Mark => {
		const move = ([x, y]: Point): Point => [x + dx, y + dy];
		if (mark.kind === 'pen') return { ...mark, points: mark.points.map(move) };
		if (mark.kind === 'text') return { ...mark, at: move(mark.at) };
		return { ...mark, from: move(mark.from), to: move(mark.to) };
	};

	const draw = (mark: Mark) => {
		if (!ctx) return;
		ctx.strokeStyle = mark.color;
		ctx.fillStyle = mark.color;
		ctx.lineCap = 'round';
		ctx.lineJoin = 'round';
		if (mark.kind === 'text') {
			ctx.font = `600 ${mark.size}px sans-serif`;
			ctx.textBaseline = 'top';
			ctx.fillText(mark.text, ...mark.at);
			return;
		}
		ctx.lineWidth = mark.width;
		ctx.beginPath();
		if (mark.kind === 'pen') {
			ctx.moveTo(...mark.points[0]);
			for (const point of mark.points) ctx.lineTo(...point);
		} else if (mark.kind === 'rect') {
			ctx.rect(...mark.from, mark.to[0] - mark.from[0], mark.to[1] - mark.from[1]);
		} else {
			const [[x1, y1], [x2, y2]] = [mark.from, mark.to];
			const angle = Math.atan2(y2 - y1, x2 - x1);
			ctx.moveTo(x1, y1);
			ctx.lineTo(x2, y2);
			for (const side of [-1, 1]) {
				ctx.moveTo(x2, y2);
				ctx.lineTo(
					x2 - mark.width * 4 * Math.cos(angle + (side * Math.PI) / 6),
					y2 - mark.width * 4 * Math.sin(angle + (side * Math.PI) / 6)
				);
			}
		}
		ctx.stroke();
	};

	const redraw = () => {
		ctx?.clearRect(0, 0, canvas.width, canvas.height);
		marks.forEach((mark, idx) =>
			draw(moving?.idx === idx ? translate(mark, moving.dx, moving.dy) : mark)
		);
		if (draft) draw(draft);
	};

	const commit = (next: Mark[]) => {
		past = [...past, marks];
		future = [];
		marks = next;
		redraw();
	};

	/** The topmost mark under a point, or -1. */
	const hit = ([x, y]: Point) => {
		const pad = 8 * scale();
		for (let idx = marks.length - 1; idx >= 0; idx--) {
			const mark = marks[idx];
			let points: Point[];
			let reach = pad;
			if (mark.kind === 'text') {
				ctx!.font = `600 ${mark.size}px sans-serif`;
				const width = ctx!.measureText(mark.text).width;
				points = [mark.at, [mark.at[0] + width, mark.at[1] + mark.size]];
			} else {
				points = mark.kind === 'pen' ? mark.points : [mark.from, mark.to];
				reach += mark.width / 2;
			}
			const xs = points.map((point) => point[0]);
			const ys = points.map((point) => point[1]);
			if (
				x >= Math.min(...xs) - reach &&
				x <= Math.max(...xs) + reach &&
				y >= Math.min(...ys) - reach &&
				y <= Math.max(...ys) + reach
			) {
				return idx;
			}
		}
		return -1;
	};

	const finishText = () => {
		if (textAt && textValue.trim()) {
			commit([
				...marks,
				{ kind: 'text', color, size: textSize, at: textAt, text: textValue.trim() }
			]);
		}
		textAt = null;
		textValue = '';
	};

	export const undo = () => {
		if (past.length === 0) return;
		future = [marks, ...future];
		marks = past[past.length - 1];
		past = past.slice(0, -1);
		redraw();
	};

	export const redo = () => {
		if (future.length === 0) return;
		past = [...past, marks];
		marks = future[0];
		future = future.slice(1);
		redraw();
	};

	/** The image with the marks drawn on it, at the image's own size. */
	export const toBlob = async (clean: Blob) => {
		finishText();
		const bitmap = await createImageBitmap(clean);
		const output = document.createElement('canvas');
		output.width = canvas.width;
		output.height = canvas.height;
		const outputCtx = output.getContext('2d')!;
		outputCtx.drawImage(bitmap, 0, 0, output.width, output.height);
		outputCtx.drawImage(canvas, 0, 0);
		return new Promise<Blob>((resolve, reject) =>
			output.toBlob((blob) => (blob ? resolve(blob) : reject()), 'image/png')
		);
	};

	const handleKeyDown = (e: KeyboardEvent) => {
		if ((e.target as Element)?.closest?.('input, textarea')) return;
		if (e.metaKey || e.ctrlKey) {
			if (e.key.toLowerCase() === 'z') {
				e.preventDefault();
				if (e.shiftKey) redo();
				else undo();
			}
			return;
		}
		const tools = { v: 'select', p: 'pen', a: 'arrow', r: 'rect', t: 'text', e: 'eraser' } as const;
		const next = tools[e.key.toLowerCase() as keyof typeof tools];
		if (next && !e.altKey) tool = next;
	};

	onMount(() => {
		canvas.width = image.naturalWidth;
		canvas.height = image.naturalHeight;
		ctx = canvas.getContext('2d');
	});
</script>

<svelte:window on:keydown={handleKeyDown} />

<!-- One finger or the left button draws; two fingers, Space-drag or Select on empty space reach panzoom. -->
<!-- svelte-ignore a11y-no-static-element-interactions -->
<canvas
	bind:this={canvas}
	class="absolute inset-0 size-full touch-none {panning
		? 'cursor-grab'
		: tool === 'select'
			? 'cursor-default'
			: tool === 'text'
				? 'cursor-text'
				: 'cursor-crosshair'}"
	on:pointerdown={async (e) => {
		pointers += 1;
		if (pointers > 1) {
			// A second finger is a pinch: drop what the first one started.
			draft = null;
			moving = null;
			erasing = false;
			redraw();
			return;
		}
		passThrough = false;
		if (panning || e.button !== 0) return;

		const point = toCanvasPoint(e);
		if (tool === 'text') {
			// Keep the browser from moving focus off the field this click opens.
			e.preventDefault();
			finishText();
			textAt = point;
			textSize = 20 * scale();
			await tick();
			textInput?.focus();
			return;
		}
		if (tool === 'select') {
			const idx = hit(point);
			if (idx < 0) {
				passThrough = true;
				return;
			}
			moving = { idx, from: point, dx: 0, dy: 0 };
		} else if (tool === 'eraser') {
			erasing = true;
			const idx = hit(point);
			if (idx >= 0) commit(marks.filter((_, i) => i !== idx));
		} else {
			const width = 4 * scale();
			draft =
				tool === 'pen'
					? { kind: 'pen', color, width, points: [point] }
					: { kind: tool, color, width, from: point, to: point };
			redraw();
		}
		canvas.setPointerCapture(e.pointerId);
	}}
	on:pointermove={(e) => {
		const point = toCanvasPoint(e);
		if (moving) {
			moving = { ...moving, dx: point[0] - moving.from[0], dy: point[1] - moving.from[1] };
			redraw();
		} else if (erasing) {
			const idx = hit(point);
			if (idx >= 0) commit(marks.filter((_, i) => i !== idx));
		} else if (draft) {
			if (draft.kind === 'pen') draft.points.push(point);
			else if (draft.kind !== 'text') draft.to = point;
			redraw();
		}
	}}
	on:pointerup={() => {
		pointers = Math.max(pointers - 1, 0);
		erasing = false;
		if (moving) {
			const { idx, dx, dy } = moving;
			moving = null;
			if (dx || dy) commit(marks.map((mark, i) => (i === idx ? translate(mark, dx, dy) : mark)));
			else redraw();
		} else if (draft) {
			const mark = draft;
			draft = null;
			const moved =
				mark.kind === 'pen' ||
				(mark.kind !== 'text' &&
					Math.hypot(mark.to[0] - mark.from[0], mark.to[1] - mark.from[1]) > 4 * scale());
			if (moved) commit([...marks, mark]);
			else redraw();
		}
	}}
	on:pointercancel={() => {
		pointers = Math.max(pointers - 1, 0);
		draft = null;
		moving = null;
		erasing = false;
		redraw();
	}}
	on:mousedown={(e) => {
		if (!panning && !passThrough) e.stopPropagation();
	}}
	on:touchstart={(e) => {
		if (e.touches.length === 1 && !passThrough) e.stopPropagation();
	}}
></canvas>

{#if textAt}
	<input
		bind:this={textInput}
		bind:value={textValue}
		aria-label={$i18n.t('Text')}
		class="absolute bg-transparent outline-hidden border-none p-0 m-0 font-semibold leading-none"
		style:left="{(textAt[0] / canvas.width) * 100}%"
		style:top="{(textAt[1] / canvas.height) * 100}%"
		style:font-size="{(textSize * canvas.offsetWidth) / canvas.width}px"
		style:width="{Math.max(textValue.length, 1) + 1}ch"
		style:color
		on:keydown={(e) => {
			if (e.key === 'Enter') {
				e.preventDefault();
				finishText();
			} else if (e.key === 'Escape') {
				// Drop the text without leaving markup.
				e.stopPropagation();
				textAt = null;
				textValue = '';
			}
		}}
		on:blur={finishText}
		on:mousedown|stopPropagation
		on:touchstart={(e) => {
			if (e.touches.length === 1) e.stopPropagation();
		}}
	/>
{/if}
