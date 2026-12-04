<script lang="ts">
	import { onMount } from 'svelte';

	export let onDone: () => void;

	const DURATION = 4000;
	// CSS px per dithered pixel.
	const CELL = 2;
	// 4×4 ordered-dither (Bayer) thresholds.
	const BAYER = [0, 8, 2, 10, 12, 4, 14, 6, 3, 11, 1, 9, 15, 7, 13, 5];

	let canvas: HTMLCanvasElement;

	onMount(() => {
		const width = Math.ceil(canvas.clientWidth / CELL);
		const height = Math.ceil(canvas.clientHeight / CELL);
		canvas.width = width;
		canvas.height = height;

		const context = canvas.getContext('2d')!;

		// Stars take the theme's text color; the canvas converts any CSS color to RGBA bytes.
		context.fillStyle = getComputedStyle(canvas).color;
		context.fillRect(0, 0, 1, 1);
		const [red, green, blue] = context.getImageData(0, 0, 1, 1).data;
		const starColor = ((255 << 24) | (blue << 16) | (green << 8) | red) >>> 0;

		const image = context.createImageData(width, height);
		const pixels = new Uint32Array(image.data.buffer);
		const light = new Float32Array(width * height);

		// Mostly faint pinpricks, with a few larger stars.
		const stars = Array.from({ length: 48 }, () => ({
			x: Math.random() * width,
			y: Math.random() * height,
			radius: 0.6 + Math.random() ** 3 * 2.4,
			phase: Math.random() * Math.PI * 2
		}));

		// One shooting star arcs across mid-night from the upper left, curving down as it falls.
		const meteorAngle = Math.PI * (0.04 + Math.random() * 0.06);
		const meteor = {
			x: width * Math.random() * 0.15,
			y: height * (0.05 + Math.random() * 0.25),
			dx: Math.cos(meteorAngle),
			dy: Math.sin(meteorAngle),
			travel: width * 0.6,
			tail: width * 0.25,
			// By the end of its flight it has dropped this far below its starting line.
			drop: width * 0.12
		};

		const start = performance.now();
		let frame = 0;

		const draw = (now: number) => {
			const progress = (now - start) / DURATION;
			if (progress >= 1) {
				onDone();
				return;
			}
			// Night rises and recedes.
			const swell = Math.sin(Math.PI * progress);

			light.fill(0);

			for (const star of stars) {
				const brightness = swell * (0.7 + 0.3 * Math.sin(now / 300 + star.phase));
				const halo = star.radius * 2;
				for (let y = Math.floor(star.y - halo); y <= star.y + halo; y++) {
					for (let x = Math.floor(star.x - halo); x <= star.x + halo; x++) {
						if (x < 0 || y < 0 || x >= width || y >= height) continue;
						const falloff = Math.max(0, 1 - Math.hypot(x - star.x, y - star.y) / halo);
						light[y * width + x] += brightness * falloff ** 2;
					}
				}
			}

			// It glides across between 25% and 75% of the night, its tail tapering behind it.
			const flight = (progress - 0.25) / 0.5;
			if (flight > 0 && flight < 1) {
				const travelled = meteor.travel * (1 - (1 - flight) ** 2);
				const fade = Math.sin(Math.PI * flight);
				for (let step = 0; step < meteor.tail; step++) {
					const along = travelled - step;
					if (along < 0) break;
					const x = Math.round(meteor.x + meteor.dx * along);
					const y = Math.round(
						meteor.y + meteor.dy * along + meteor.drop * (along / meteor.travel) ** 2
					);
					if (x < 0 || y < 0 || x >= width || y >= height) continue;
					light[y * width + x] += fade * (1 - step / meteor.tail) ** 2 * 0.6;
				}
			}

			for (let i = 0; i < light.length; i++) {
				const x = i % width;
				const y = (i / width) | 0;
				const lit = light[i] > (BAYER[(y & 3) * 4 + (x & 3)] + 0.5) / 16;
				pixels[i] = lit ? starColor : 0;
			}
			context.putImageData(image, 0, 0);

			frame = requestAnimationFrame(draw);
		};

		frame = requestAnimationFrame(draw);
		return () => cancelAnimationFrame(frame);
	});
</script>

<div
	class="night pointer-events-none absolute inset-0 z-[1] bg-base-0 text-base-900 dark:bg-base-900 dark:text-base-50"
	style="--duration: {DURATION}ms;"
	aria-hidden="true"
>
	<canvas bind:this={canvas} class="size-full [image-rendering:pixelated]"></canvas>
</div>

<style>
	.night {
		opacity: 0;
		animation: night var(--duration) ease-in-out;
	}

	@keyframes night {
		25%,
		75% {
			opacity: 1;
		}
	}
</style>
