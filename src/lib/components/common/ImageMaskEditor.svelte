<script lang="ts">
	import { onMount } from 'svelte';

	/** The viewer's image, already loaded: the canvas takes its natural size. */
	export let image: HTMLImageElement;
	/** The image's current mask, painted back onto the canvas so it can be adjusted. */
	export let base: ImageBitmap | null = null;
	/** Space is held: let the drag reach panzoom instead of painting. */
	export let panning = false;

	export let erase = false;
	export let size = 40;
	/** Read-only for the viewer: what Undo and Done can act on. */
	export let canUndo = false;
	export let dirty = false;

	type Stroke = { erase: boolean; width: number; points: [number, number][] };

	let canvas: HTMLCanvasElement;
	let ctx: CanvasRenderingContext2D | null = null;
	let strokes: Stroke[] = [];
	let stroke: Stroke | null = null;
	let pointers = 0;

	$: canUndo = strokes.length > 0;
	$: dirty = strokes.length > 0 || !!base;

	const drawSegment = (s: Stroke, from: [number, number], to: [number, number]) => {
		if (!ctx) return;
		ctx.globalCompositeOperation = s.erase ? 'destination-out' : 'source-over';
		ctx.strokeStyle = '#38bdf8';
		ctx.lineWidth = s.width;
		ctx.lineCap = 'round';
		ctx.lineJoin = 'round';
		ctx.beginPath();
		ctx.moveTo(...from);
		ctx.lineTo(...to);
		ctx.stroke();
	};

	const redraw = () => {
		ctx?.clearRect(0, 0, canvas.width, canvas.height);
		if (ctx && base) {
			ctx.globalCompositeOperation = 'source-over';
			ctx.drawImage(base, 0, 0, canvas.width, canvas.height);
		}
		for (const s of strokes) {
			s.points.forEach((point, idx) => drawSegment(s, s.points[Math.max(idx - 1, 0)], point));
		}
	};

	// Repaint once the viewer hands over the saved mask.
	$: if (ctx && base) redraw();

	const toCanvasPoint = (e: PointerEvent): [number, number] => {
		const rect = canvas.getBoundingClientRect();
		return [
			((e.clientX - rect.left) * canvas.width) / rect.width,
			((e.clientY - rect.top) * canvas.height) / rect.height
		];
	};

	export const undo = () => {
		strokes = strokes.slice(0, -1);
		redraw();
	};

	export const clear = () => {
		strokes = [];
		base = null;
		redraw();
	};

	/** The paint itself: the painted area opaque, the rest transparent. */
	export const toBlob = () =>
		new Promise<Blob>((resolve, reject) =>
			canvas.toBlob((blob) => (blob ? resolve(blob) : reject()), 'image/png')
		);

	const handleKeyDown = (e: KeyboardEvent) => {
		if (e.metaKey || e.ctrlKey || e.altKey) {
			if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'z') {
				e.preventDefault();
				undo();
			}
		} else if (e.key === '[') {
			size = Math.max(size - 8, 4);
		} else if (e.key === ']') {
			size = Math.min(size + 8, 160);
		} else if (e.key.toLowerCase() === 'b') {
			erase = false;
		} else if (e.key.toLowerCase() === 'e') {
			erase = true;
		}
	};

	onMount(() => {
		canvas.width = image.naturalWidth;
		canvas.height = image.naturalHeight;
		ctx = canvas.getContext('2d');
		redraw();
	});
</script>

<svelte:window on:keydown={handleKeyDown} />

<!-- One finger or the left button paints; two fingers or Space-drag reach panzoom. -->
<!-- svelte-ignore a11y-no-static-element-interactions -->
<canvas
	bind:this={canvas}
	class="absolute inset-0 size-full opacity-50 touch-none {panning
		? 'cursor-grab'
		: 'cursor-crosshair'}"
	on:pointerdown={(e) => {
		pointers += 1;
		if (pointers > 1) {
			// A second finger is a pinch: drop the stroke the first one started.
			stroke = null;
			redraw();
			return;
		}
		if (panning || e.button !== 0) return;

		canvas.setPointerCapture(e.pointerId);
		const point = toCanvasPoint(e);
		const rect = canvas.getBoundingClientRect();
		stroke = { erase, width: (size * canvas.width) / rect.width, points: [point] };
		drawSegment(stroke, point, point);
	}}
	on:pointermove={(e) => {
		if (!stroke) return;
		const point = toCanvasPoint(e);
		drawSegment(stroke, stroke.points[stroke.points.length - 1], point);
		stroke.points.push(point);
	}}
	on:pointerup={() => {
		pointers = Math.max(pointers - 1, 0);
		if (!stroke) return;
		strokes = [...strokes, stroke];
		stroke = null;
	}}
	on:pointercancel={() => {
		pointers = Math.max(pointers - 1, 0);
		stroke = null;
		redraw();
	}}
	on:mousedown={(e) => {
		if (!panning) e.stopPropagation();
	}}
	on:touchstart={(e) => {
		if (e.touches.length === 1) e.stopPropagation();
	}}
></canvas>
