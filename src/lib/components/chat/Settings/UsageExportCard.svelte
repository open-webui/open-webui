<script lang="ts">
	import { getContext, tick } from 'svelte';
	import type { Writable } from 'svelte/store';

	import type { UserUsageResponse } from '$lib/apis/users';
	import { WEBUI_BASE_URL } from '$lib/constants';
	import { WEBUI_NAME, user } from '$lib/stores';
	import { formatNumber } from '$lib/utils';

	const i18n: Writable<any> = getContext('i18n');

	export let usage: UserUsageResponse;
	export let year: number;
	export let modelName: (id: string | null) => string;

	let container: HTMLElement;
	let emblem: HTMLCanvasElement;
	let logo = '';

	// Laid out like the Enterprise Plus sheet: a grey label column, one content edge, number
	// triplets and two-column lists, regular weight only. Sizes are in px so the image ignores the
	// UI scale setting.
	const EMBLEM_WIDTH = 230;
	const EMBLEM_HEIGHT = 150;
	const EMPTY = '#EFEFEF';
	// Kept close to black and white: the top model is near black, the next three faintly tinted
	// greys, and every other model a plain grey.
	const COLORS = ['#1F1F1F', '#6F7F96', '#9C8574', '#7E8C80'];
	const OTHER = '#9A9A9A';
	// How much of the model's color a day takes in each quartile of active days.
	const STRENGTH = [0.35, 0.6, 0.82, 1];

	type Day = { date: Date; messages: number; models: Record<string, number> };

	$: language = $i18n.language;
	$: ranked = usage.top_models.slice(0, COLORS.length);
	$: rankedIds = ranked.map((model) => model.model_id);

	$: days = (() => {
		const byDate = new Map(usage.heatmap.map((day) => [day.date, day]));
		const result: Day[] = [];
		for (let d = new Date(year, 0, 1); d.getFullYear() === year; d.setDate(d.getDate() + 1)) {
			const date = `${year}-${`${d.getMonth() + 1}`.padStart(2, '0')}-${`${d.getDate()}`.padStart(2, '0')}`;
			const day = byDate.get(date);
			result.push({ date: new Date(d), messages: day?.messages ?? 0, models: day?.models ?? {} });
		}
		return result;
	})();
	$: offset = new Date(year, 0, 1).getDay();
	$: weeks = Math.ceil((offset + days.length) / 7);

	// Busyness is ranked by the quartiles of the year's active days.
	$: cuts = (() => {
		const active = days
			.map((day) => day.messages)
			.filter((count) => count > 0)
			.sort((a, b) => a - b);
		return [0.25, 0.5, 0.75].map((q) => active[Math.floor(q * (active.length - 1))] ?? 0);
	})();

	$: tokens = usage.heatmap.reduce((sum, day) => sum + day.tokens, 0);
	$: modelsUsed = new Set(usage.heatmap.flatMap((day) => Object.keys(day.models ?? {}))).size;
	$: chats = usage.totals.period_chats;
	$: activeDays = usage.totals.active_days;
	$: peak = days.reduce((best, day) => (day.messages > best.messages ? day : best), days[0]);

	$: weekdays = Array.from({ length: 7 }, (_, weekday) =>
		days.filter((day) => day.date.getDay() === weekday).reduce((sum, day) => sum + day.messages, 0)
	);
	$: busiestWeekday = weekdays.indexOf(Math.max(...weekdays));
	$: months = Array.from({ length: 12 }, (_, month) => {
		const list = days.filter((day) => day.date.getMonth() === month);
		const totals: Record<string, number> = {};
		for (const day of list) {
			for (const [id, count] of Object.entries(day.models)) totals[id] = (totals[id] ?? 0) + count;
		}
		const first = days.findIndex((day) => day.date.getMonth() === month);
		return {
			label: new Date(year, month, 1).toLocaleString(language, { month: 'short' }),
			column: Math.floor((offset + first) / 7) + 1,
			messages: list.reduce((sum, day) => sum + day.messages, 0),
			ink: color(totals, rankedIds)
		};
	});
	$: busiestMonth = months.reduce(
		(best, month, i) => (month.messages > months[best].messages ? i : best),
		0
	);

	$: activity = [
		[
			formatNumber(chats),
			$i18n.t('chats'),
			$i18n.t('{{chats}} per active day', {
				chats: activeDays ? Math.round((chats / activeDays) * 10) / 10 : 0
			})
		],
		[
			formatNumber(tokens),
			$i18n.t('tokens'),
			$i18n.t('{{tokens}} per chat', { tokens: formatNumber(chats ? tokens / chats : 0) })
		],
		[
			$i18n.t('{{count}} days', { count: usage.totals.longest_streak }),
			$i18n.t('longest streak'),
			peak?.messages
				? $i18n.t('Peak: {{date}}, {{messages}} messages', {
						date: peak.date.toLocaleDateString(language, { month: 'short', day: 'numeric' }),
						messages: formatNumber(peak.messages)
					})
				: ''
		]
	];
	$: rhythm = [
		[
			new Date(2024, 0, 7 + busiestWeekday).toLocaleDateString(language, { weekday: 'long' }),
			$i18n.t('busiest weekday'),
			$i18n.t('{{messages}} messages', { messages: formatNumber(weekdays[busiestWeekday] ?? 0) })
		],
		[
			months[busiestMonth]?.label ?? '',
			$i18n.t('busiest month'),
			$i18n.t('{{messages}} messages', {
				messages: formatNumber(months[busiestMonth]?.messages ?? 0)
			})
		],
		[duration(usage.totals.longest_chat_seconds), $i18n.t('longest chat'), $i18n.t('All time')]
	];
	$: mostly = $i18n.t('Mostly {{models}}.', {
		models: new Intl.ListFormat(language, { type: 'conjunction' }).format(
			ranked.slice(0, 3).map((model) => modelName(model.model_id))
		)
	});

	$: if (emblem) drawEmblem(months.map((month) => ({ messages: month.messages, ink: month.ink })));

	// The color of the most used model in `totals`.
	function color(totals: Record<string, number>, rankedIds: string[]) {
		const top = Object.entries(totals).sort((a, b) => b[1] - a[1])[0]?.[0];
		const rank = top ? rankedIds.indexOf(top) : -1;
		return rank >= 0 ? COLORS[rank] : OTHER;
	}

	// The model's color mixed toward white by the day's busyness.
	const shade = (day: Day) => {
		if (!day.messages) return EMPTY;
		const level = cuts.filter((cut) => day.messages > cut).length;
		const hex = parseInt(color(day.models, rankedIds).slice(1), 16);
		const mix = (channel: number) => Math.round(255 - (255 - channel) * STRENGTH[level]);
		return `rgb(${mix(hex >> 16)}, ${mix((hex >> 8) & 255)}, ${mix(hex & 255)})`;
	};

	function duration(seconds: number) {
		const hours = Math.floor(seconds / 3600);
		const minutes = Math.floor((seconds % 3600) / 60);
		return hours ? `${hours}h ${minutes}m` : `${minutes}m`;
	}

	// The emblem: one slab per month, raycast from a three-quarter view and drawn as a 1-bit
	// ordered dither, ported from the graphics repo's lib/raycast.mjs and lib/dither.mjs.
	const YAW = 52;
	const PITCH = 27;
	const BLOCK = 2;
	const FILL = 0.92;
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

	const drawEmblem = (months: { messages: number; ink: string }[]) => {
		const most = Math.max(0, ...months.map((month) => month.messages));
		const boxes: Box[] = months.map((month, i) => ({
			min: [i * 1.3, 0, 0],
			max: [i * 1.3 + 1, 0.3 + 4.5 * (most ? month.messages / most : 0), 1.6],
			ink: month.ink
		}));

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

		// Frame the slabs in the middle of the canvas.
		const corners = boxes.flatMap(({ min, max }) =>
			[min[0], max[0]].flatMap((x) =>
				[min[1], max[1]].flatMap((y) => [min[2], max[2]].map((z) => [x, y, z]))
			)
		);
		const us = corners.map((c) => dot(c, right));
		const vs = corners.map((c) => dot(c, up));
		const depth = corners.reduce((sum, c) => sum + dot(c, dir), 0) / corners.length;
		const [u0, u1, v0, v1] = [Math.min(...us), Math.max(...us), Math.min(...vs), Math.max(...vs)];
		const target = [0, 1, 2].map(
			(k) => right[k] * ((u0 + u1) / 2) + up[k] * ((v0 + v1) / 2) + dir[k] * depth
		);
		const nx = EMBLEM_WIDTH / BLOCK;
		const ny = EMBLEM_HEIGHT / BLOCK;
		const scale = Math.max((u1 - u0) / (nx * FILL), (v1 - v0) / (ny * FILL));

		emblem.width = EMBLEM_WIDTH * 2;
		emblem.height = EMBLEM_HEIGHT * 2;
		const ctx = emblem.getContext('2d') as CanvasRenderingContext2D;
		ctx.scale(2, 2);
		for (let by = 0; by < ny; by++) {
			for (let bx = 0; bx < nx; bx++) {
				const u = (bx + 0.5 - nx / 2) * scale;
				const v = (ny / 2 - by - 0.5) * scale;
				const origin = [0, 1, 2].map((k) => target[k] + right[k] * u + up[k] * v - dir[k] * 100);
				const hit = trace(boxes, origin, dir);
				let coverage = 0;
				let ink = '#000000';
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
		// Inlined so the renderer doesn't need to fetch it.
		logo = await toDataURL(`${WEBUI_BASE_URL}/static/favicon.png`).catch(() => '');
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

<div use:portal aria-hidden="true" class="pointer-events-none fixed top-0 start-[-9999px]">
	<div
		bind:this={container}
		data-usage-export
		class="flex size-[1080px] flex-col bg-white px-[72px] pt-[64px] pb-[56px] font-sans text-[17px] leading-[24px] font-normal text-[#0A0A0A]"
	>
		<div class="flex items-center justify-between gap-[24px] text-[16px]">
			<div class="flex min-w-0 items-center gap-[10px]">
				{#if logo}
					<img
						src={logo}
						alt=""
						class="size-[26px] rounded-[7px] border border-[#ececec] object-cover"
					/>
				{/if}
				<span class="truncate">{$WEBUI_NAME}</span>
				<span class="truncate text-[#7a7a7a]">{$user?.name ?? ''}</span>
			</div>
			<div class="shrink-0 text-[#7a7a7a]">{year}</div>
		</div>

		<div class="mt-[48px] flex items-start justify-between gap-[32px]">
			<div class="min-w-0">
				<div class="text-[58px] leading-[60px] tracking-[-0.025em]">
					<div>
						{$i18n.t('{{messages}} messages.', { messages: formatNumber(usage.totals.messages) })}
					</div>
					<div>{$i18n.t('{{days}} active days.', { days: activeDays.toLocaleString() })}</div>
				</div>
				{#if ranked.length > 0}
					<div class="mt-[20px] truncate text-[22px] leading-[30px] text-[#7a7a7a]">{mostly}</div>
				{/if}
			</div>
			<canvas
				bind:this={emblem}
				class="shrink-0"
				style="width: {EMBLEM_WIDTH}px; height: {EMBLEM_HEIGHT}px; image-rendering: pixelated;"
			></canvas>
		</div>

		<div class="mt-[52px] grid grid-cols-[176px_1fr]">
			<div class="text-[#7a7a7a]">{$i18n.t('Activity')}</div>
			<div class="grid grid-cols-3">
				{#each activity as [value, unit, detail]}
					<div class="min-w-0">
						<div class="text-[40px] leading-[44px] tracking-[-0.02em]">{value}</div>
						<div class="text-[#7a7a7a]">{unit}</div>
						<div class="truncate">{detail}</div>
					</div>
				{/each}
			</div>
		</div>

		<div class="mt-[44px] grid grid-cols-[176px_1fr]">
			<div class="text-[#7a7a7a]">{$i18n.t('The year')}</div>
			<div>
				<div
					class="grid grid-flow-col grid-rows-7 gap-[3px]"
					style="grid-template-columns: repeat({weeks}, minmax(0, 1fr));"
				>
					{#each days as day, index}
						<!-- Jan 1 starts on its weekday's row; the rest flow after it. -->
						<div
							class="aspect-square rounded-[2px]"
							style="background-color: {shade(day)};{index === 0
								? ` grid-row-start: ${offset + 1};`
								: ''}"
						></div>
					{/each}
				</div>
				<div
					class="mt-[8px] grid text-[14px] leading-[18px] text-[#7a7a7a]"
					style="grid-template-columns: repeat({weeks}, minmax(0, 1fr));"
				>
					{#each months as month}
						<div class="whitespace-nowrap" style="grid-column: {month.column} / span 4;">
							{month.label}
						</div>
					{/each}
				</div>
			</div>
		</div>

		{#if ranked.length > 0}
			<div class="mt-[40px] grid grid-cols-[176px_1fr]">
				<div class="text-[#7a7a7a]">{$i18n.t('Top models')}</div>
				<div class="grid grid-cols-2 gap-x-[32px] gap-y-[14px]">
					{#each ranked as model, idx}
						<div class="flex min-w-0 gap-[12px]">
							<div
								class="mt-[6px] size-[12px] shrink-0 rounded-[3px]"
								style="background-color: {COLORS[idx]};"
							></div>
							<div class="min-w-0">
								<div class="truncate">{modelName(model.model_id)}</div>
								<div class="text-[#7a7a7a]">
									{$i18n.t('{{messages}} messages · {{percent}}%', {
										messages: formatNumber(model.messages),
										percent: usage.totals.assistant_messages
											? Math.round((model.messages / usage.totals.assistant_messages) * 100)
											: 0
									})}
								</div>
							</div>
						</div>
					{/each}
				</div>
			</div>
		{/if}

		<div class="mt-[40px] grid grid-cols-[176px_1fr]">
			<div class="text-[#7a7a7a]">{$i18n.t('Rhythm')}</div>
			<div class="grid grid-cols-3">
				{#each rhythm as [value, unit, detail]}
					<div class="min-w-0">
						<div class="truncate text-[40px] leading-[44px] tracking-[-0.02em]">{value}</div>
						<div class="text-[#7a7a7a]">{unit}</div>
						<div class="truncate">{detail}</div>
					</div>
				{/each}
			</div>
		</div>

		<div class="mt-auto flex justify-between gap-[24px] text-[14px] text-[#7a7a7a]">
			<div>{$i18n.t('{{count}} models used', { count: modelsUsed })}</div>
			{#if $WEBUI_NAME.includes('Open WebUI')}
				<div>openwebui.com</div>
			{/if}
		</div>
	</div>
</div>
