<script lang="ts">
	import { getContext, onMount, type Snippet } from 'svelte';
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
	const GAP = 10;
	const ROW = 69;

	type Widget = Required<Pick<SavedWidget, 'id' | 'w' | 'h'>> & Pick<SavedWidget, 'x'>;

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

	// Until resized, an added widget takes half of Home's width, and a clock, with one time to read, a quarter. Home's
	// own take all of it, Activity at one height whatever it shows, so the centred composer doesn't jump when its rows
	// arrive.
	$: toSized = ({ id, x, w, h }: SavedWidget): Widget => ({
		id,
		x,
		w: w ?? (isHomeOwn(id) ? STEPS : homeBuiltinOf(id) === 'clock' ? SMALLEST : STEPS / 2),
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
	$: spanOf = (widget: Widget) => Math.min(widget.w, steps);
	$: step = (width - GAP * (steps - 1)) / steps + GAP;
	// A tile stays in the column it was put in. One never placed goes to the first gap, and a narrow pane, with half
	// the columns, packs them all.
	$: columnOf = (widget: Widget) =>
		widget.x === undefined || steps < STEPS
			? ''
			: `${Math.min(widget.x, STEPS - spanOf(widget)) + 1} / `;

	$: names = homeWidgetLabels((key) => $i18n.t(key));

	let grid: HTMLElement;

	/** How many columns a tile starting at this point on screen is from the start of the grid. */
	const columnAt = (left: number, tileWidth: number) => {
		const bounds = grid.getBoundingClientRect();
		const offset =
			document.documentElement.dir === 'rtl' ? bounds.right - left - tileWidth : left - bounds.left;
		return Math.round(offset / step);
	};

	/** Every tile kept in the column it is in now, so changing one doesn't slide the others along. */
	const pinned = () => {
		if (steps < STEPS) return $homeWidgets;
		const columns = new Map(
			[...grid.children].map((tile) => {
				const { left, width } = tile.getBoundingClientRect();
				return [(tile as HTMLElement).dataset.id, columnAt(left, width)];
			})
		);
		return $homeWidgets.map((widget) =>
			columns.has(widget.id) ? { ...widget, x: columns.get(widget.id) } : widget
		);
	};

	const onDragOver = (event: DragEvent) => {
		if (!draggedId) return;
		event.preventDefault();
		const widget = widgets.find(({ id }) => id === draggedId);
		if (!widget || steps < STEPS) return;
		const tileWidth = spanOf(widget) * step - GAP;
		// The pointer holds the tile by the middle of its top (HomeWidget.svelte).
		const x = Math.max(
			0,
			Math.min(columnAt(event.clientX - tileWidth / 2, tileWidth), STEPS - spanOf(widget))
		);
		if (x !== widget.x)
			show($homeWidgets.map((item) => (item.id === draggedId ? { ...item, x } : item)));
	};

	// Widgets that were here when Home opened were asked about before; later ones are new.
	const opened = new Set($homeWidgets.map(({ id }) => id));

	// Fill the tile, once its new size is settled.
	$: activityTile = widgets.find(({ id }) => id === HOME_ACTIVITY);
	$: activityRows = activityTile && !resizingId ? rowsIn(activityTile) : 0;
	$: if (activityRows) refreshActivity(localStorage.token, activityRows);

	onMount(() => {
		refreshActiveFolders(localStorage.token);
	});

	// Changes go to everything saved, with what isn't showing now kept as it is.
	const show = (next: SavedWidget[]) => settings.set({ ...$settings, homeWidgets: next });
	const save = async (next: SavedWidget[]) => {
		show(next);
		await updateUserSettings(localStorage.token, { ui: { homeWidgets: next } }).catch((error) =>
			toast.error(`${error}`)
		);
	};

	/** Puts a tile where another one is. */
	const moved = (id: string, targetId: string) => {
		const to = $homeWidgets.findIndex((widget) => widget.id === targetId);
		const next = $homeWidgets.filter((widget) => widget.id !== id);
		next.splice(to, 0, $homeWidgets.find((widget) => widget.id === id)!);
		return next;
	};

	const removed = (id: string) =>
		isHomeOwn(id)
			? $homeWidgets.map((widget) => (widget.id === id ? { ...widget, hidden: true } : widget))
			: $homeWidgets.filter((widget) => widget.id !== id);

	const resized = (widget: Widget, w: number, h: number) => {
		// Half of Home is the least a list's titles can be read in, or a message typed.
		const narrowest = isHomeOwn(widget.id) ? STEPS / 2 : SMALLEST;
		const span = Math.max(
			narrowest,
			Math.min(Math.round(w), steps < STEPS ? steps : STEPS - (widget.x ?? 0))
		);
		const size = {
			// As wide as a narrow pane goes says nothing about how wide it is on a wide one.
			w: span === steps && widget.w > steps ? widget.w : span,
			...(!fitsContent(widget.id) && { h: Math.max(SMALLEST, Math.min(Math.round(h), STEPS)) })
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
			save($homeWidgets);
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
		save(resized(widget, spanOf(widget) + x, widget.h + y!));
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
		<HomeCalendar rows={rowsIn(widget)} />
	{:else if builtin === 'waiting'}
		<HomeWaiting rows={rowsIn(widget)} />
	{:else if builtin === 'automation'}
		<HomeAutomation {id} />
	{:else if builtin === 'note'}
		<HomeNote {id} />
	{:else if builtin === 'clock'}
		<HomeClock {id} />
	{:else}
		<HomeUsage />
	{/if}
{/snippet}

<!-- Rows of a pixel let a tile be as tall as its content, with its gap as a margin. -->
<div class="text-start" style="margin-bottom: -{GAP}px" bind:clientWidth={width}>
	<!-- Not a <ul>: the app's styles for text in lists would reach the message box. -->
	<div
		bind:this={grid}
		role="list"
		class="grid"
		on:dragover={onDragOver}
		on:drop|preventDefault
		style="column-gap: {GAP}px; grid-auto-flow: dense; grid-auto-rows: 1px; grid-template-columns: repeat({steps}, minmax(0, 1fr))"
		aria-label={$i18n.t('Widgets')}
	>
		{#each tiles as widget (widget.id)}
			{@const fits = fitsContent(widget.id)}
			{@const builtin = homeBuiltinOf(widget.id)}
			{@const height = fits ? Math.ceil(contentHeights[widget.id] ?? 0) : heightOf(widget.h)}
			<!-- The message box's halo reaches past it, so it goes behind the other tiles. -->
			<div
				role="listitem"
				data-id={widget.id}
				class="relative transition-opacity"
				class:opacity-40={draggedId === widget.id}
				style="order: {widgets.indexOf(widget)}; z-index: {widget.id === HOME_COMPOSER
					? 0
					: 1}; margin-bottom: {GAP}px; grid-column: {columnOf(widget)}span {spanOf(
					widget
				)}; grid-row: span {height + GAP}"
				on:dragenter={() => {
					if (draggedId && draggedId !== widget.id) show(moved(draggedId, widget.id));
				}}
			>
				<HomeWidget
					{widget}
					name={names[builtin ?? widget.id] ?? ''}
					added={!opened.has(widget.id)}
					{editing}
					onRemove={widget.id === HOME_COMPOSER ? undefined : () => save(removed(widget.id))}
					onDrag={(dragging) => {
						if (dragging) show(pinned());
						draggedId = dragging ? widget.id : null;
						if (!dragging) save($homeWidgets);
					}}
				>
					{#if fits}
						<div bind:clientHeight={contentHeights[widget.id]}>
							{#if widget.id === HOME_GREETING}
								{@render greeting()}
							{:else}
								{@render composer()}
							{/if}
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
