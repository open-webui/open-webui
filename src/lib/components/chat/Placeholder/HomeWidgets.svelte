<script lang="ts">
	import { getContext, onMount, type Snippet } from 'svelte';
	import { toast } from 'svelte-sonner';
	import type i18nType from '$lib/i18n';

	import {
		canUseArtifacts,
		HOME_ACTIVITY,
		homeWidgets,
		refreshActiveFolders,
		refreshActivity,
		settings,
		type HomeWidget as SavedWidget
	} from '$lib/stores';
	import { updateUserSettings } from '$lib/apis/users';
	import HomeWidget from './HomeWidget.svelte';

	/** The Activity list, given how many rows fit and what its menu needs to act for the tile. */
	export let activity: Snippet<
		[number, Snippet<[(() => void)?]>, (event: DragEvent) => void, () => void]
	>;
	export let activityHasMenu = false;

	const i18n: typeof i18nType = getContext('i18n');

	// The grid is fine enough to feel free, while edges still line up. A narrow pane shows half as many steps.
	const STEPS = 8;
	const SMALLEST = 2;
	const GAP = 10;
	const ROW = 69;

	type Widget = Required<Pick<SavedWidget, 'id' | 'w' | 'h'>> & Pick<SavedWidget, 'x'>;
	const isList = (id: string) => id === HOME_ACTIVITY;

	// In rem, as the lists set them: the space above a list's rows, with the tile's padding, and one row.
	const LIST_TOP = 2.5;
	const LIST_ROW = 1.6875;
	const getRem = (_settings: unknown) =>
		parseFloat(getComputedStyle(document.documentElement).fontSize);
	$: rem = getRem($settings);
	const heightOf = (h: number) => h * (ROW + GAP) - GAP;
	// Rounded, as the rows stretch or shrink a little to end where the tile does.
	$: rowsIn = (widget: Widget) =>
		Math.max(1, Math.round((heightOf(widget.h) / rem - LIST_TOP) / LIST_ROW));

	// Until resized, an artifact takes half of Home's width. Activity takes all of it, at one height whatever it shows,
	// so the centred composer doesn't jump when its rows arrive.
	$: toSized = ({ id, x, w, h }: SavedWidget): Widget => ({
		id,
		x,
		w: w ?? (isList(id) ? STEPS : STEPS / 2),
		h: h ?? (isList(id) ? 3 : 2)
	});

	let width = 0;
	let draggedId: string | null = null;
	let resizingId: string | null = null;

	$: widgets = $homeWidgets
		.filter(({ id, hidden }) => !hidden && (isList(id) || $canUseArtifacts))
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
		// The pointer holds the tile by its top right corner (HomeWidget.svelte).
		const x = Math.max(
			0,
			Math.min(columnAt(event.clientX + 16 - tileWidth, tileWidth), STEPS - spanOf(widget))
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
		isList(id)
			? $homeWidgets.map((widget) => (widget.id === id ? { ...widget, hidden: true } : widget))
			: $homeWidgets.filter((widget) => widget.id !== id);

	const resized = (widget: Widget, w: number, h: number) => {
		// Half of Home is the least a list's titles can be read in.
		const narrowest = isList(widget.id) ? STEPS / 2 : SMALLEST;
		const span = Math.max(
			narrowest,
			Math.min(Math.round(w), steps < STEPS ? steps : STEPS - (widget.x ?? 0))
		);
		const size = {
			// As wide as a narrow pane goes says nothing about how wide it is on a wide one.
			w: span === steps && widget.w > steps ? widget.w : span,
			h: Math.max(SMALLEST, Math.min(Math.round(h), STEPS))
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

{#snippet activityList(
	actions: Snippet<[(() => void)?]>,
	onDragStart: (event: DragEvent) => void,
	onDragEnd: () => void
)}
	<div class="h-full px-2.5 py-2">
		{@render activity(
			rowsIn(widgets.find(({ id }) => id === HOME_ACTIVITY)!),
			actions,
			onDragStart,
			onDragEnd
		)}
	</div>
{/snippet}

{#if widgets.length}
	<!-- Widgets have padding of their own, so the section sits closer to what is above it. -->
	<div class="-mt-3 mb-5 text-start" bind:clientWidth={width}>
		<ul
			bind:this={grid}
			class="grid"
			on:dragover={onDragOver}
			on:drop|preventDefault
			style="gap: {GAP}px; grid-auto-flow: dense; grid-auto-rows: {ROW}px; grid-template-columns: repeat({steps}, minmax(0, 1fr))"
			aria-label={$i18n.t('Widgets')}
		>
			{#each tiles as widget (widget.id)}
				{@const position = widgets.indexOf(widget)}
				<li
					data-id={widget.id}
					class="group/tile relative transition-opacity"
					class:opacity-40={draggedId === widget.id}
					style="order: {position}; grid-column: {columnOf(widget)}span {spanOf(
						widget
					)}; grid-row: span {widget.h}"
					on:dragenter={() => {
						if (draggedId && draggedId !== widget.id) show(moved(draggedId, widget.id));
					}}
				>
					<HomeWidget
						{widget}
						list={isList(widget.id) ? activityList : undefined}
						name={isList(widget.id) ? $i18n.t('Activity') : ''}
						hasMenu={isList(widget.id) && activityHasMenu}
						added={!opened.has(widget.id)}
						onRemove={() => save(removed(widget.id))}
						onEarlier={position > 0
							? () => save(moved(widget.id, widgets[position - 1].id))
							: undefined}
						onLater={position < widgets.length - 1
							? () => save(moved(widget.id, widgets[position + 1].id))
							: undefined}
						onDrag={(dragging) => {
							if (dragging) show(pinned());
							draggedId = dragging ? widget.id : null;
							if (!dragging) save($homeWidgets);
						}}
					/>
					<!-- A page in a frame would swallow the drag. Only now do tiles show where they end. -->
					{#if draggedId || resizingId}<div
							class="absolute inset-0 rounded-2xl border border-base-100/50 dark:border-base-800/40"
						></div>{/if}
					<button
						type="button"
						class="resize-handle absolute end-0 bottom-0 flex size-5 cursor-nwse-resize touch-none items-end justify-end p-1.5 text-base-300 transition hover:text-base-500 rtl:cursor-nesw-resize dark:text-base-600 dark:hover:text-base-400"
						class:shown={resizingId === widget.id}
						aria-label={$i18n.t('Resize')}
						aria-keyshortcuts="ArrowLeft ArrowRight ArrowUp ArrowDown"
						on:pointerdown={(event) => onResizeStart(event, widget)}
						on:keydown={(event) => onResizeKeydown(event, widget)}
					>
						<span
							class="size-2 shrink-0 rounded-ee-[0.5rem] border-e-[1.5px] border-b-[1.5px] border-current"
						></span>
					</button>
				</li>
			{/each}
		</ul>
	</div>
{/if}

<style>
	/* Touch has no hover, so it always shows the handle. */
	@media (hover: hover) {
		.resize-handle {
			opacity: 0;
		}
		li:hover .resize-handle,
		.resize-handle:focus-visible,
		.resize-handle.shown {
			opacity: 1;
		}
	}
</style>
