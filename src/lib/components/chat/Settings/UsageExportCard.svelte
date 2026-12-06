<script lang="ts">
	import { getContext, tick } from 'svelte';
	import type { Writable } from 'svelte/store';

	import type { UserUsageResponse } from '$lib/apis/users';
	import { WEBUI_API_BASE_URL, WEBUI_BASE_URL } from '$lib/constants';
	import { WEBUI_NAME, user } from '$lib/stores';
	import { formatNumber } from '$lib/utils';

	const i18n: Writable<any> = getContext('i18n');

	export let usage: UserUsageResponse;
	export let year: number;
	export let modelName: (id: string | null) => string;

	let container: HTMLElement;
	let object: HTMLCanvasElement;
	let logo = '';
	let avatar = '';

	// Sizes are in px so the image ignores the UI scale setting. The look follows the graphics
	// repo's design.md: white field, regular weight, and one object drawn as a 1-bit dither.
	const WIDTH = 920;
	const HEIGHT = 380;
	const OTHER = '#0A0A0A';
	// One color per top model, in rank order, named in the footer; other models are drawn in black.
	const COLORS = ['#FF6A00', '#2F6BFF', '#F04BA0'];

	type Day = { messages: number; models: Record<string, number> };

	$: tokens = usage.heatmap.reduce((sum, day) => sum + day.tokens, 0);
	$: models = new Set(usage.heatmap.flatMap((day) => Object.keys(day.models ?? {}))).size;
	$: stats = [
		[formatNumber(usage.totals.period_chats), $i18n.t('Chats')],
		[formatNumber(tokens), $i18n.t('Tokens')],
		[formatNumber(models), $i18n.t('Models')],
		[`${usage.totals.longest_streak.toLocaleString()}d`, $i18n.t('Longest streak')]
	];
	$: ranked = usage.top_models.slice(0, COLORS.length).map((model) => model.model_id);
	// Split around the placeholder so the model names can carry their colors.
	$: [mostlyBefore, mostlyAfter] = $i18n
		.t('Mostly {{models}}', { models: '\u0000' })
		.split('\u0000');

	// One row per month, one entry per day.
	$: months = Array.from({ length: 12 }, (_, month) => {
		const byDate = new Map(usage.heatmap.map((day) => [day.date, day]));
		const days: Day[] = [];
		for (let d = new Date(year, month, 1); d.getMonth() === month; d.setDate(d.getDate() + 1)) {
			const date = `${year}-${`${month + 1}`.padStart(2, '0')}-${`${d.getDate()}`.padStart(2, '0')}`;
			const day = byDate.get(date);
			days.push({ messages: day?.messages ?? 0, models: day?.models ?? {} });
		}
		return days;
	});

	$: if (object) drawObject(months, ranked);

	// The color of the day's most used model.
	const color = (day: Day, ranked: string[]) => {
		const top = Object.entries(day.models).sort((a, b) => b[1] - a[1])[0]?.[0];
		const rank = top ? ranked.indexOf(top) : -1;
		return rank >= 0 ? COLORS[rank] : OTHER;
	};

	// The object: the year as a block of columns, one per day, months running front to back with
	// January at the back. A column's height steps with the quartile of its day's messages. It is
	// raycast from a three-quarter view and drawn as a 1-bit ordered dither, ported from the graphics
	// repo's lib/raycast.mjs and lib/dither.mjs, sampling one ray per dither block.
	const YAW = 14;
	const PITCH = 40;
	const BLOCK = 2;
	// Column heights for an empty day and for each quartile of active days.
	const HEIGHTS = [0.16, 0.9, 1.8, 3, 4.4];
	const LIGHT = normalize([-0.45, 0.85, -0.55]);
	const NORMALS = [
		[-1, 0, 0],
		[1, 0, 0],
		[0, -1, 0],
		[0, 1, 0],
		[0, 0, -1],
		[0, 0, 1]
	];
	// Ink coverage for the visible faces: side (+x), top (+y) and front (-z).
	const TONES: Record<number, number> = { 1: 0.72, 3: 0.08, 4: 0.3 };
	const SHADOW = 0.25;
	const FLOOR_SHADOW = 0.3;
	const BAYER = [
		[0, 48, 12, 60, 3, 51, 15, 63],
		[32, 16, 44, 28, 35, 19, 47, 31],
		[8, 56, 4, 52, 11, 59, 7, 55],
		[40, 24, 36, 20, 43, 27, 39, 23],
		[2, 50, 14, 62, 1, 49, 13, 61],
		[34, 18, 46, 30, 33, 17, 45, 29],
		[10, 58, 6, 54, 9, 57, 5, 53],
		[42, 26, 38, 22, 41, 25, 37, 21]
	];

	type Vec = number[];
	type Box = { min: Vec; max: Vec; ink: string };

	function normalize(v: Vec) {
		const length = Math.hypot(...v);
		return v.map((x) => x / length);
	}
	const dot = (a: Vec, b: Vec) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];

	const trace = (boxes: Box[], origin: Vec, dir: Vec) => {
		let best = Infinity;
		let box = -1;
		let face = -1;
		boxes.forEach(({ min, max }, b) => {
			let t0 = -Infinity;
			let t1 = Infinity;
			let axis = -1;
			let sign = 0;
			for (let a = 0; a < 3; a++) {
				if (Math.abs(dir[a]) < 1e-12) {
					if (origin[a] < min[a] || origin[a] > max[a]) return;
					continue;
				}
				let ta = (min[a] - origin[a]) / dir[a];
				let tb = (max[a] - origin[a]) / dir[a];
				let s = -1;
				if (ta > tb) {
					[ta, tb] = [tb, ta];
					s = 1;
				}
				if (ta > t0) {
					t0 = ta;
					axis = a;
					sign = s;
				}
				t1 = Math.min(t1, tb);
				if (t0 > t1) return;
			}
			if (t1 > 1e-6 && t0 > 1e-6 && t0 < best) {
				best = t0;
				box = b;
				face = axis * 2 + (sign > 0 ? 1 : 0);
			}
		});
		return { t: best, box, face };
	};

	const drawObject = (months: Day[][], ranked: string[]) => {
		const active = months
			.flat()
			.map((day) => day.messages)
			.filter((count) => count > 0)
			.sort((a, b) => a - b);
		const cuts = [0.25, 0.5, 0.75].map((q) => active[Math.floor(q * (active.length - 1))] ?? 0);
		const boxes: Box[] = months.flatMap((days, month) =>
			days.map((day, d) => {
				const level = day.messages ? 1 + cuts.filter((cut) => day.messages > cut).length : 0;
				return {
					min: [d, 0, 11 - month],
					max: [d + 0.8, HEIGHTS[level], 11 - month + 0.8],
					ink: day.messages ? color(day, ranked) : OTHER
				};
			})
		);

		const yaw = (YAW * Math.PI) / 180;
		const pitch = (PITCH * Math.PI) / 180;
		const dir = [
			-Math.cos(pitch) * Math.sin(yaw),
			-Math.sin(pitch),
			Math.cos(pitch) * Math.cos(yaw)
		];
		const right = normalize([-dir[2], 0, dir[0]]);
		const up = [
			right[1] * dir[2] - right[2] * dir[1],
			right[2] * dir[0] - right[0] * dir[2],
			right[0] * dir[1] - right[1] * dir[0]
		];

		// Span the full width and stand on the bottom edge.
		const corners = boxes.flatMap(({ min, max }) =>
			[min[0], max[0]].flatMap((x) =>
				[min[1], max[1]].flatMap((y) => [min[2], max[2]].map((z) => [x, y, z]))
			)
		);
		const us = corners.map((c) => dot(c, right));
		const vs = corners.map((c) => dot(c, up));
		const depth = corners.reduce((sum, c) => sum + dot(c, dir), 0) / corners.length;
		const [u0, u1, v0, v1] = [Math.min(...us), Math.max(...us), Math.min(...vs), Math.max(...vs)];
		const nx = Math.floor(WIDTH / BLOCK);
		const ny = Math.floor(HEIGHT / BLOCK);
		const scale = Math.max((u1 - u0) / nx, (v1 - v0) / ny);
		const target = [0, 1, 2].map(
			(k) => right[k] * ((u0 + u1) / 2) + up[k] * (v0 + (ny / 2 - 1) * scale) + dir[k] * depth
		);

		object.width = WIDTH * 2;
		object.height = HEIGHT * 2;
		const ctx = object.getContext('2d') as CanvasRenderingContext2D;
		ctx.scale(2, 2);
		for (let by = 0; by < ny; by++) {
			for (let bx = 0; bx < nx; bx++) {
				const u = (bx + 0.5 - nx / 2) * scale;
				const v = (ny / 2 - by - 0.5) * scale;
				const origin = [0, 1, 2].map((k) => target[k] + right[k] * u + up[k] * v - dir[k] * 200);
				const hit = trace(boxes, origin, dir);
				let coverage = 0;
				let ink = OTHER;
				if (hit.box >= 0) {
					const normal = NORMALS[hit.face];
					const point = origin.map((x, k) => x + dir[k] * hit.t + normal[k] * 1e-4);
					const shaded = trace(boxes, point, LIGHT).box >= 0;
					coverage = Math.min(1, (TONES[hit.face] ?? 0.5) + (shaded ? SHADOW : 0));
					ink = boxes[hit.box].ink;
				} else {
					// Contact shadow on the floor, faded out before the edges.
					const t = -origin[1] / dir[1];
					const point = [origin[0] + dir[0] * t, 1e-4, origin[2] + dir[2] * t];
					const edge = Math.min(bx, by, nx - 1 - bx, ny - 1 - by) / (Math.min(nx, ny) * 0.12);
					if (trace(boxes, point, LIGHT).box >= 0) coverage = FLOOR_SHADOW * Math.min(1, edge);
				}
				if (coverage * 64 > BAYER[by % 8][bx % 8] + 0.5) {
					ctx.fillStyle = ink;
					ctx.fillRect(bx * BLOCK, by * BLOCK, BLOCK, BLOCK);
				}
			}
		}
	};

	const toDataURL = async (url: string) => {
		const blob = await (await fetch(url)).blob();
		return new Promise<string>((resolve, reject) => {
			const reader = new FileReader();
			reader.onloadend = () => resolve(reader.result as string);
			reader.onerror = reject;
			reader.readAsDataURL(blob);
		});
	};

	const portal = (node: HTMLElement) => {
		document.body.appendChild(node);
		return { destroy: () => node.remove() };
	};

	/** Renders the card to a PNG blob. */
	export const render = async () => {
		// Inlined so the renderer doesn't need to fetch them.
		[logo, avatar] = await Promise.all([
			toDataURL(`${WEBUI_BASE_URL}/static/favicon.png`).catch(() => ''),
			toDataURL(`${WEBUI_API_BASE_URL}/users/${$user?.id}/profile/image`).catch(() => '')
		]);
		await tick();

		const { default: html2canvas } = await import('html2canvas-pro');
		const canvas = await html2canvas(container, {
			backgroundColor: '#ffffff',
			scale: 2,
			logging: false,
			// The card sits off-screen; bring the copy into view so it is drawn.
			onclone: (clonedDocument) => {
				const clone = clonedDocument.querySelector<HTMLElement>('[data-usage-export]');
				if (clone?.parentElement) clone.parentElement.style.left = '0';
			}
		});
		return new Promise<Blob>((resolve, reject) =>
			canvas.toBlob((blob) => (blob ? resolve(blob) : reject(new Error('Export failed'))))
		);
	};
</script>

<div use:portal aria-hidden="true" class="pointer-events-none fixed top-0 left-[-9999px]">
	<div
		bind:this={container}
		data-usage-export
		class="flex size-[1080px] flex-col justify-between bg-white p-[80px] font-sans text-[24px] leading-[32px] font-normal text-[#0A0A0A]"
	>
		<div class="flex h-[36px] items-center justify-between gap-[32px]">
			<div class="flex min-w-0 items-center gap-[14px]">
				{#if logo}
					<img
						src={logo}
						alt=""
						class="size-[36px] rounded-[9px] border border-[#ececec] object-cover"
					/>
				{/if}
				<div class="truncate">{$WEBUI_NAME}</div>
			</div>
			<div class="shrink-0 text-[#7a7a7a]">{year}</div>
		</div>

		<div class="flex items-end justify-between gap-[48px]">
			<div class="shrink-0">
				<div class="text-[128px] leading-[112px] tracking-[-0.04em]">
					{formatNumber(usage.totals.messages)}
				</div>
				<div class="mt-[16px] text-[#7a7a7a]">{$i18n.t('messages')}</div>
			</div>
			<div class="grid grid-cols-[auto_auto] gap-x-[56px] gap-y-[16px]">
				{#each stats as [value, label]}
					<div class="whitespace-nowrap">
						<span class="text-[32px] tracking-[-0.02em]">{value}</span>
						<span class="text-[#7a7a7a]">{label}</span>
					</div>
				{/each}
			</div>
		</div>

		<canvas
			bind:this={object}
			class="block w-[920px]"
			style="height: {HEIGHT}px; image-rendering: pixelated;"
		></canvas>

		<div class="flex h-[40px] items-center justify-between gap-[32px]">
			<div class="flex min-w-0 items-center gap-[14px]">
				{#if avatar}
					<img src={avatar} alt="" class="size-[40px] rounded-full object-cover" />
				{/if}
				<div class="truncate">{$user?.name ?? ''}</div>
			</div>
			{#if ranked.length > 0}
				<div class="min-w-0 truncate text-[22px] text-[#7a7a7a]">
					{mostlyBefore}{#each ranked as id, idx}{idx > 0 ? ', ' : ''}<span
							style="color: {COLORS[idx]};">{modelName(id)}</span
						>{/each}{mostlyAfter}
				</div>
			{/if}
		</div>
	</div>
</div>
