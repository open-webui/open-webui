<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import { getContext, onMount, tick, type Snippet } from 'svelte';
	import { toast } from 'svelte-sonner';
	import type i18nType from '$lib/i18n';

	import {
		canUseArtifacts,
		HOME_ACTIVITY,
		HOME_COMPOSER,
		HOME_GREETING,
		fitsContent,
		homeBuiltinOf,
		homeBuiltins,
		homeWidgetLabels,
		homeWidgets,
		isHomeOwn,
		refreshActiveFolders,
		refreshActivity,
		settings,
		type HomeBuiltin,
		type HomeWidget as SavedWidget
	} from '$lib/stores';
	import { updateUserSettings } from '$lib/apis/users';
	import { announce } from '$lib/utils/announce';
	import { withListFocus } from '$lib/utils/listFocus';
	import Icon from '$lib/components/chat/FileNav/Icon.svelte';
	import HomeAutomation from './HomeAutomation.svelte';
	import HomeCalendar from './HomeCalendar.svelte';
	import HomeClock from './HomeClock.svelte';
	import HomeNote from './HomeNote.svelte';
	import HomeTasks from './HomeTasks.svelte';
	import HomeUsage from './HomeUsage.svelte';
	import HomeWaiting from './HomeWaiting.svelte';
	import HomeWidget from './HomeWidget.svelte';

	/** Widgets can be moved, resized and removed. */
	export let editing = false;
	export let greeting: Snippet;
	export let composer: Snippet;
	/** The Activity list, given how many rows fit. */
	export let activity: Snippet<[number]>;

	const i18n: typeof i18nType = getContext('i18n');

	// The grid is fine enough to feel free, while edges still line up. A narrow pane shows half as many steps.
	const STEPS = 8;
	const SMALLEST = 2;
	// A time is short enough for one step.
	const SMALLEST_CLOCK = 1;
	const GAP = 10;
	const ROW = 69;

	type Widget = Required<Pick<SavedWidget, 'id' | 'w' | 'h'>> &
		Pick<SavedWidget, 'x' | 'gap' | 'analog' | 'month'>;

	// In rem, as the lists set them: the space above a list's rows, with the tile's padding, and one row.
	const LIST_TOP = 2.75;
	const LIST_ROW = 1.6875;
	const getRem = (_settings: unknown) =>
		parseFloat(getComputedStyle(document.documentElement).fontSize);
	$: rem = getRem($settings);
	const heightOf = (h: number) => h * (ROW + GAP) - GAP;
	// Rounded, as the rows stretch or shrink a little to end where the tile does.
	$: rowsIn = (widget: Widget) =>
		Math.max(1, Math.round((heightOf(widget.h) / rem - LIST_TOP) / LIST_ROW));

	// Until resized, an added widget takes half of Home's width, unless it says otherwise here. Home's own take all of
	// it, Activity at one height whatever it shows, so the centred composer doesn't jump when its rows arrive.
	const STARTING_WIDTHS: Partial<Record<HomeBuiltin, number>> = { clock: SMALLEST, calendar: 6 };
	const startingWidth = (id: string) => {
		const builtin = homeBuiltinOf(id);
		return isHomeOwn(id) ? STEPS : ((builtin && STARTING_WIDTHS[builtin]) ?? STEPS / 2);
	};
	$: toSized = ({ id, x, gap, w, h, analog, month }: SavedWidget): Widget => ({
		id,
		x,
		gap,
		analog,
		month,
		w: w ?? startingWidth(id),
		h: h ?? (id === HOME_ACTIVITY ? 3 : 2)
	});

	let width = 0;
	let contentHeights: Record<string, number> = {};
	let draggedId: string | null = null;
	let resizingId: string | null = null;

	/** Widgets of a feature someone lost stay in their list, for when it's back. */
	const canShow = (id: string, builtins: HomeBuiltin[], artifacts: boolean) => {
		const builtin = homeBuiltinOf(id);
		return isHomeOwn(id) || (builtin ? builtins.includes(builtin) : artifacts);
	};
	$: widgets = $homeWidgets
		.filter(({ id, hidden }) => !hidden && canShow(id, $homeBuiltins, $canUseArtifacts))
		.map(toSized);
	// Moving a frame in the document loads its page again, so tiles stay put there and only their order changes.
	$: tiles = [...widgets].sort((a, b) => (a.id < b.id ? -1 : 1));
	$: steps = width && width < 512 ? STEPS / 2 : STEPS;
	// A narrow pane only has room for halves, so tiles there line up and leave no slivers.
	$: unit = steps < STEPS ? steps / 2 : 1;
	$: spanOf = (widget: Widget) => Math.min(Math.ceil(widget.w / unit) * unit, steps);
	// Less than half of Home is only wide enough for what's next.
	$: fitsMonth = (widget: Widget) => spanOf(widget) >= STEPS / 2;
	$: step = (width - GAP * (steps - 1)) / steps + GAP;

	type Place = { x: number; y: number; w: number; height: number; gap: number };
	type Columns = Pick<Place, 'x' | 'w'>;
	const share = (a: Columns, b: Columns) => a.x < b.x + b.w && b.x < a.x + a.w;
	/** Where the tiles in these columns end. */
	const bottomOf = (tiles: Place[], x: number, w: number) =>
		tiles
			.filter((tile) => share(tile, { x, w }))
			.reduce((y, tile) => Math.max(y, tile.y + tile.height + GAP), 0);
	// In their order, tiles go below what is above them in their columns, past the rows left empty there, so none passes
	// another to fill a gap. A tile stays in the column it was put in. One never placed goes where it sits highest, as
	// all do in a narrow pane, with half the columns.
	$: places = widgets.reduce((placed, widget) => {
		const w = spanOf(widget);
		const content = Math.ceil(contentHeights[widget.id] ?? 0);
		const height =
			widget.id === HOME_GREETING && w < steps
				? // Whole rows, to line up with the tiles beside it.
					heightOf(Math.max(1, Math.ceil((content + GAP) / (ROW + GAP))))
				: fitsContent(widget.id)
					? content
					: heightOf(widget.h);
		const highest = (x: number) => bottomOf([...placed.values()], x, w);
		const x =
			widget.x === undefined || steps < STEPS
				? Array.from({ length: steps - w + 1 }, (_, x) => x).reduce((best, x) =>
						highest(x) < highest(best) ? x : best
					)
				: Math.min(widget.x, steps - w);
		const gap = steps < STEPS ? 0 : (widget.gap ?? 0);
		return placed.set(widget.id, { x, y: highest(x) + gap * (ROW + GAP), w, height, gap });
	}, new Map<string, Place>());

	$: names = homeWidgetLabels((key) => $i18n.t(key));

	let grid: HTMLElement;

	/** How many columns a tile starting at this point on screen is from the start of the grid. */
	const columnAt = (left: number, tileWidth: number) => {
		const bounds = grid.getBoundingClientRect();
		const offset =
			document.documentElement.dir === 'rtl' ? bounds.right - left - tileWidth : left - bounds.left;
		return Math.round(offset / step / unit) * unit;
	};

	/**
	 * Every tile kept in the column it is in now, so changing one doesn't slide the others along. A narrow pane stacks
	 * them in this order, so ones under each other stay together: next is the first across with none left above it.
	 */
	const pinned = () => {
		if (steps < STEPS) return $homeWidgets;
		const left = [...places].map(([id, place]) => ({ id, ...place })).sort((a, b) => a.x - b.x);
		const shown: SavedWidget[] = [];
		while (left.length) {
			const next = left.findIndex(
				(tile) => !left.some((other) => other.y < tile.y && share(other, tile))
			);
			const [{ id, x }] = left.splice(next, 1);
			shown.push({ ...$homeWidgets.find((widget) => widget.id === id)!, x });
		}
		return $homeWidgets.map((widget) => (places.has(widget.id) ? shown.shift()! : widget));
	};

	// Where the tiles were when the drag began, top to bottom. Going by that rather than where they are by now, the same
	// spot always means the same place.
	let started: (Place & { id: string })[] = [];
	let startedTop = 0;
	const scrolled = () => {
		let top = 0;
		for (let element = grid.parentElement; element; element = element.parentElement)
			top += element.scrollTop;
		return top;
	};
	const onDragStart = (id: string) => {
		startedTop = grid.getBoundingClientRect().top + scrolled();
		started = [...places]
			.map(([id, place]) => ({ id, ...place }))
			.sort((a, b) => a.y - b.y || a.x - b.x);
		draggedId = id;
		show(pinned());
	};

	const onDragOver = (event: DragEvent) => {
		const from = started.find(({ id }) => id === draggedId);
		if (!from) return;
		event.preventDefault();
		const tileWidth = from.w * step - GAP;
		// The pointer holds the tile by the middle of its top (HomeWidget.svelte).
		const x = Math.max(
			0,
			Math.min(columnAt(event.clientX - tileWidth / 2, tileWidth), steps - from.w)
		);
		place(from, x, event.clientY + scrolled() - startedTop);
	};

	/**
	 * Puts the tile in the row it is held at: below the ones in its columns it is held past the middle of, and above the
	 * rest, which make room if they have to. Any other tile stays where it is.
	 */
	const place = (from: (typeof started)[number], x: number, y: number, top = y) => {
		const { w, height } = from;
		const others = started.filter((tile) => tile !== from);
		const shares = (tile: Place, x: number) => share(tile, { x, w });
		const isAbove = (tile: Place) => shares(tile, x) && tile.y + tile.height / 2 < y;
		const index = others.findLastIndex(isAbove) + 1;
		const below = others.slice(index).find((tile) => shares(tile, x));

		const placed: Place[] = [];
		const next = others.toSpliced(index, 0, { ...from, x }).map((tile) => {
			const item = $homeWidgets.find(({ id }) => id === tile.id)!;
			if (steps < STEPS) return item;
			const bottom = bottomOf(placed, tile.x, tile.w);
			const rowsTo = (y: number) => Math.max(0, (y - bottom) / (ROW + GAP));
			let gap = Math.round(rowsTo(tile.y));
			if (tile.id === from.id)
				gap = Math.min(
					Math.round(rowsTo(top)),
					below ? Math.floor(rowsTo(below.y - height - GAP)) : Infinity
				);
			// One it was moved past takes the room it left.
			else if (tile.y > from.y && isAbove(tile) && shares(tile, from.x)) gap = tile.gap;
			placed.push({ ...tile, y: bottom + gap * (ROW + GAP) });
			return { ...item, x: tile.x, gap };
		});
		if (
			next.every(
				({ id, x, gap }, index) =>
					id === widgets[index]?.id && x === widgets[index].x && gap === widgets[index].gap
			)
		)
			return;
		const ids = new Set(next.map(({ id }) => id));
		show($homeWidgets.map((item) => (ids.has(item.id) ? next.shift()! : item)));
	};

	const neighborOf = (tiles: Map<string, Place>, id: string, direction: number) => {
		const from = tiles.get(id)!;
		return [...tiles.values()]
			.filter((tile) => share(tile, from) && (tile.y - from.y) * direction > 0)
			.sort((a, b) => (a.y - b.y) * direction)[0];
	};
	const move = async (id: string, name: string, across: number, down: number) => {
		onDragStart(id);
		draggedId = null;
		const from = started.find((tile) => tile.id === id)!;
		const next = down ? neighborOf(places, id, down) : undefined;
		if (across) {
			const edges = started.flatMap((tile) => [tile.x, tile.x + tile.w, tile.x + tile.w - from.w]);
			const x = [0, steps - from.w, ...edges]
				.filter((x) => x >= 0 && x <= steps - from.w && (x - from.x) * across > 0)
				.sort((a, b) => (a - b) * across)[0];
			place(from, x, from.y);
		} else if (down > 0) place(from, from.x, next!.y + next!.height / 2 + 1, 0);
		else place(from, from.x, next?.y ?? 0);
		await tick();
		await save(pinned());
		announce($i18n.t('Moved {{name}}', { name }));
	};

	// Widgets that were here when Home opened were asked about before; later ones are new.
	const opened = new Set($homeWidgets.map(({ id }) => id));

	// Fill the tile, once its new size is settled.
	$: activityTile = widgets.find(({ id }) => id === HOME_ACTIVITY);
	$: activityRows = activityTile && !resizingId ? rowsIn(activityTile) : 0;
	$: if (activityRows) refreshActivity(getAccessToken(), activityRows);

	onMount(() => {
		refreshActiveFolders(getAccessToken());
	});

	// Changes go to everything saved, with what isn't showing now kept as it is.
	const show = (next: SavedWidget[]) => settings.set({ ...$settings, homeWidgets: next });
	const save = async (next: SavedWidget[]) => {
		show(next);
		await updateUserSettings(getAccessToken(), { ui: { homeWidgets: next } }).catch((error) =>
			toast.error(`${error}`)
		);
	};

	const removed = (id: string) =>
		isHomeOwn(id)
			? $homeWidgets.map((widget) => (widget.id === id ? { ...widget, hidden: true } : widget))
			: $homeWidgets.filter((widget) => widget.id !== id);

	const resized = (widget: Widget, w: number, h: number) => {
		const smallest = homeBuiltinOf(widget.id) === 'clock' ? SMALLEST_CLOCK : SMALLEST;
		// Half of Home is the least a list's titles can be read in, or a message typed.
		const narrowest = isHomeOwn(widget.id) ? STEPS / 2 : smallest;
		const span = Math.max(
			narrowest,
			Math.min(Math.round(w / unit) * unit, steps < STEPS ? steps : STEPS - (widget.x ?? 0))
		);
		const shown = spanOf({ ...widget, w: span });
		const size = {
			// Looking as wide as before in a narrow pane says nothing about how wide it is on a wide one.
			w: shown === spanOf(widget) ? widget.w : shown,
			...(!fitsContent(widget.id) && { h: Math.max(smallest, Math.min(Math.round(h), STEPS)) })
		};
		return $homeWidgets.map((item) => (item.id === widget.id ? { ...item, ...size } : item));
	};

	const onResizeStart = (event: PointerEvent, widget: Widget) => {
		if (event.button) return;
		event.preventDefault();
		const handle = event.currentTarget as HTMLElement;
		handle.setPointerCapture(event.pointerId);
		resizingId = widget.id;
		show(pinned());
		const start = toSized($homeWidgets.find(({ id }) => id === widget.id)!);

		const { offsetWidth, offsetHeight } = handle.parentElement!;
		const pace = document.documentElement.dir === 'rtl' ? -1 : 1;
		const onMove = (move: PointerEvent) =>
			show(
				resized(
					start,
					(offsetWidth + GAP + (move.clientX - event.clientX) * pace) / step,
					(offsetHeight + GAP + move.clientY - event.clientY) / (ROW + GAP)
				)
			);
		const onEnd = () => {
			handle.removeEventListener('pointermove', onMove);
			resizingId = null;
			save(pinned());
		};
		handle.addEventListener('pointermove', onMove);
		handle.addEventListener('lostpointercapture', onEnd, { once: true });
	};

	const onResizeKeydown = (event: KeyboardEvent, widget: Widget) => {
		const [x, y] =
			{ ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[event.key] ??
			[];
		if (x === undefined) return;
		event.preventDefault();
		save(resized(widget, spanOf(widget) + x * unit, widget.h + y!));
	};
</script>

{#snippet activityList()}
	<div class="h-full px-5 py-2.5">
		{@render activity(rowsIn(widgets.find(({ id }) => id === HOME_ACTIVITY)!))}
	</div>
{/snippet}

{#snippet builtinWidget(widget: Widget, builtin: HomeBuiltin)}
	<!-- What it is about, as in "note:<id>". -->
	{@const id = widget.id.slice(builtin.length + 1)}
	{#if builtin === 'tasks'}
		<HomeTasks rows={rowsIn(widget)} />
	{:else if builtin === 'calendar'}
		<HomeCalendar rows={rowsIn(widget)} month={fitsMonth(widget) && widget.month !== false} />
	{:else if builtin === 'waiting'}
		<HomeWaiting rows={rowsIn(widget)} />
	{:else if builtin === 'automation'}
		<HomeAutomation {id} />
	{:else if builtin === 'note'}
		<HomeNote {id} />
	{:else if builtin === 'clock'}
		<HomeClock {id} w={spanOf(widget)} h={widget.h} analog={widget.analog} />
	{:else}
		<HomeUsage />
	{/if}
{/snippet}

{#snippet calendarMonth(widget: SavedWidget)}
	{@const month = widget.month !== false}
	<button
		type="button"
		role="menuitemcheckbox"
		aria-checked={month}
		on:click={() =>
			save($homeWidgets.map((item) => (item.id === widget.id ? { ...item, month: !month } : item)))}
	>
		<span class="flex-1 text-start">{$i18n.t('Month')}</span>
		{#if month}<Icon name="check" class="size-3!" />{/if}
	</button>
	<hr class="border-base-50/30 dark:border-base-800/30" />
{/snippet}

{#snippet clockFaces(widget: SavedWidget)}
	{#each [[false, $i18n.t('Digital')], [true, $i18n.t('Analog')]] as const as [analog, label]}
		<button
			type="button"
			role="menuitemradio"
			aria-checked={analog === !!widget.analog}
			on:click={() =>
				save($homeWidgets.map((item) => (item.id === widget.id ? { ...item, analog } : item)))}
		>
			<span class="flex-1 text-start">{label}</span>
			{#if analog === !!widget.analog}<Icon name="check" class="size-3!" />{/if}
		</button>
	{/each}
	<hr class="border-base-50/30 dark:border-base-800/30" />
{/snippet}

{#snippet moves(widget: SavedWidget, name: string)}
	{@const { x, y, w } = places.get(widget.id)!}
	{@const forward = document.documentElement.dir === 'rtl' ? -1 : 1}
	{#each [[$i18n.t('Move up'), 0, -1, y > 0], [$i18n.t('Move down'), 0, 1, !!neighborOf(places, widget.id, 1)], [$i18n.t('Move left'), -forward, 0, forward > 0 ? x > 0 : x + w < steps], [$i18n.t('Move right'), forward, 0, forward > 0 ? x + w < steps : x > 0]] as const as [label, across, down, enabled]}
		{#if !across || steps === STEPS}
			<button
				type="button"
				class="disabled:opacity-40"
				disabled={!enabled}
				on:click={() => setTimeout(() => move(widget.id, name, across, down))}>{label}</button
			>
		{/if}
	{/each}
{/snippet}

<!-- Rows of a pixel let a tile be as tall as its content, with its gap as a margin. -->
<div class="text-start" style="margin-bottom: -{GAP}px" bind:clientWidth={width}>
	<!-- Not a <ul>: the app's styles for text in lists would reach the message box. -->
	<div
		bind:this={grid}
		role="list"
		class="isolate grid [overflow-anchor:none]"
		on:dragover={onDragOver}
		on:drop|preventDefault
		style="column-gap: {GAP}px; grid-auto-rows: 1px; grid-template-columns: repeat({steps}, minmax(0, 1fr))"
		aria-label={$i18n.t('Widgets')}
	>
		{#each tiles as widget (widget.id)}
			{@const fits = fitsContent(widget.id)}
			{@const builtin = homeBuiltinOf(widget.id)}
			{@const place = places.get(widget.id)!}
			<!-- The message box's halo reaches past it, so it goes behind the other tiles. -->
			<div
				role="listitem"
				data-id={widget.id}
				class="relative transition-opacity"
				class:opacity-40={draggedId === widget.id}
				style="z-index: {widget.id === HOME_COMPOSER
					? 0
					: 1}; margin-bottom: {GAP}px; grid-column: {place.x +
					1} / span {place.w}; grid-row: {place.y + 1} / span {place.height + GAP}"
			>
				<HomeWidget
					{widget}
					name={widget.id === HOME_COMPOSER
						? $i18n.t('Message')
						: (names[builtin ?? widget.id] ?? '')}
					added={!opened.has(widget.id)}
					{editing}
					options={builtin === 'clock'
						? clockFaces
						: builtin === 'calendar' && fitsMonth(widget)
							? calendarMonth
							: undefined}
					{moves}
					onRemove={widget.id === HOME_COMPOSER
						? undefined
						: () => withListFocus(grid, widget.id, () => void save(removed(widget.id)))}
					onDrag={(dragging) => {
						if (dragging) return onDragStart(widget.id);
						draggedId = null;
						save(pinned());
					}}
				>
					{#if fits}
						<div class="flex h-full flex-col justify-center">
							<div bind:clientHeight={contentHeights[widget.id]}>
								{#if widget.id === HOME_GREETING}
									{@render greeting()}
								{:else}
									{@render composer()}
								{/if}
							</div>
						</div>
					{:else if widget.id === HOME_ACTIVITY}
						{@render activityList()}
					{:else if builtin}
						{@render builtinWidget(widget, builtin)}
					{/if}
				</HomeWidget>
				{#if editing}
					<div
						class="pointer-events-none absolute inset-0 rounded-2xl border border-base-100/50 dark:border-base-800/40"
					></div>
					<button
						type="button"
						class="absolute end-0 bottom-0 flex size-5 touch-none items-end justify-end p-1.5 text-base-300 transition hover:text-base-500 dark:text-base-600 dark:hover:text-base-400 {fits
							? 'cursor-ew-resize'
							: 'cursor-nwse-resize rtl:cursor-nesw-resize'}"
						aria-label={$i18n.t('Resize')}
						aria-keyshortcuts={fits
							? 'ArrowLeft ArrowRight'
							: 'ArrowLeft ArrowRight ArrowUp ArrowDown'}
						on:pointerdown={(event) => onResizeStart(event, widget)}
						on:keydown={(event) => onResizeKeydown(event, widget)}
					>
						<span
							class="size-2 shrink-0 rounded-ee-[0.5rem] border-e-[1.5px] border-b-[1.5px] border-current"
						></span>
					</button>
				{/if}
			</div>
		{/each}
	</div>
</div>
