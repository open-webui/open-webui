<script lang="ts">
	import { getPageContext } from '$lib/utils/page';
	const { goto, url: pageUrl, tab: pageTab, active } = getPageContext();

	import { onMount, getContext, tick } from 'svelte';
	import { toast } from 'svelte-sonner';

	import { WEBUI_NAME, config, mobile, showSidebar, user } from '$lib/stores';
	import {
		getCalendars,
		getCalendarEvents,
		getCalendarEventById,
		updateCalendarEvent,
		deleteCalendar,
		type CalendarModel,
		type CalendarEventModel
	} from '$lib/apis/calendar';
	import CalendarView from '$lib/components/calendar/CalendarView.svelte';
	import CalendarSidebar from '$lib/components/calendar/CalendarSidebar.svelte';
	import CalendarEventModal from '$lib/components/calendar/CalendarEventModal.svelte';
	import CreateCalendarModal from '$lib/components/calendar/CreateCalendarModal.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import SidebarIcon from '$lib/components/icons/Sidebar.svelte';
	import CalendarIcon from '$lib/components/icons/Calendar.svelte';
	import Select from '$lib/components/common/Select.svelte';
	import Check from '$lib/components/icons/Check.svelte';
	import ChevronDown from '$lib/components/icons/ChevronDown.svelte';

	const i18n = getContext<typeof import('$lib/i18n').default>('i18n');

	let loaded = false;
	let calendars: CalendarModel[] = [];
	let events: CalendarEventModel[] = [];
	let visibleCalendarIds: Set<string> = new Set();

	let view: 'month' | 'week' | 'day' = 'month';
	let currentDate = new Date();

	let calendarView: CalendarView;
	let occurrenceStart: number;
	let showEventModal = false;
	let editEvent: CalendarEventModel | null = null;
	let defaultStartAt: number | null = null;
	let showCreateCalendarModal = false;
	let editCalendar: CalendarModel | null = null;
	let showCalendarList = false;

	const MONTH_NAMES = [
		'January',
		'February',
		'March',
		'April',
		'May',
		'June',
		'July',
		'August',
		'September',
		'October',
		'November',
		'December'
	];
	const DAY_NAMES = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];

	function getVisibleRange(): { start: string; end: string } {
		const d = new Date(currentDate);
		let start: Date;
		let end: Date;

		if (view === 'month') {
			start = new Date(d.getFullYear(), d.getMonth(), 1);
			start.setDate(start.getDate() - start.getDay());
			end = new Date(start);
			end.setDate(end.getDate() + 42);
		} else if (view === 'week') {
			start = new Date(d);
			start.setDate(start.getDate() - start.getDay());
			start.setHours(0, 0, 0, 0);
			end = new Date(start);
			end.setDate(end.getDate() + 7);
		} else {
			start = new Date(d.getFullYear(), d.getMonth(), d.getDate());
			end = new Date(start);
			end.setDate(end.getDate() + 1);
		}

		return {
			start: start.toISOString(),
			end: end.toISOString()
		};
	}

	async function loadCalendars() {
		try {
			calendars = (await getCalendars(localStorage.token)) ?? [];
			visibleCalendarIds = new Set(calendars.map((c) => c.id));
		} catch (err) {
			console.error('loadCalendars', err);
			calendars = [];
		}
	}

	async function loadEvents() {
		try {
			const { start, end } = getVisibleRange();
			events = await getCalendarEvents(localStorage.token, start, end);
		} catch (err) {
			toast.error(`${err}`);
		}
	}

	async function refresh() {
		await loadEvents();
	}

	function toggleCalendar(id: string) {
		const next = new Set(visibleCalendarIds);
		if (next.has(id)) {
			next.delete(id);
		} else {
			next.add(id);
		}
		visibleCalendarIds = next;
	}

	async function handleDeleteCalendar(id: string) {
		try {
			const result = await deleteCalendar(localStorage.token, id);
			if (result) {
				toast.success($i18n.t('Calendar deleted'));
				await loadCalendars();
				await refresh();
			} else {
				toast.error($i18n.t('Failed to delete calendar'));
			}
		} catch (err) {
			toast.error(`${err}`);
		}
	}

	function handleCreateEvent(e: CustomEvent<{ start_at: number }>) {
		editEvent = null;
		defaultStartAt = e.detail.start_at;
		showEventModal = true;
	}

	async function handleEventClick(e: CustomEvent<CalendarEventModel>) {
		const evt = e.detail;
		if (evt.meta?.automation_id) {
			if (evt.meta?.chat_id) {
				goto(`/c/${evt.meta.chat_id}`);
			} else {
				goto(`/automations/${evt.meta.automation_id}`);
			}
			return;
		}
		occurrenceStart = evt.start_at;
		editEvent = evt.instance_id
			? ((await getCalendarEventById(localStorage.token, evt.id)) ?? evt)
			: evt;
		defaultStartAt = null;
		showEventModal = true;
	}

	async function handleMoveEvent(
		e: CustomEvent<{ event: CalendarEventModel; start_at: number; end_at: number | null }>
	) {
		const { event, start_at, end_at } = e.detail;
		events = events.map((x) => (x.id === event.id ? { ...x, start_at, end_at } : x));
		try {
			await updateCalendarEvent(localStorage.token, event.id, {
				start_at,
				end_at: end_at ?? undefined
			});
		} catch (err) {
			toast.error(`${err}`);
		}
		await refresh();
	}

	async function handleNavigate() {
		await tick();
		refresh();
	}

	async function handleDateSelect(date: Date) {
		showCalendarList = false;
		currentDate = date;
		view = 'day';
		await tick();
		refresh();
	}

	function handleCreateCalendar() {
		editCalendar = null;
		showCreateCalendarModal = true;
	}

	function handleEditCalendar(cal: CalendarModel) {
		editCalendar = cal;
		showCreateCalendarModal = true;
	}

	async function handleCalendarCreated() {
		await loadCalendars();
		await refresh();
	}

	function handleNewEvent() {
		editEvent = null;
		defaultStartAt = null;
		showEventModal = true;
	}

	function navigateCalendar(delta: number) {
		const d = new Date(currentDate);
		if (view === 'month') {
			d.setDate(1);
			d.setMonth(d.getMonth() + delta);
		} else if (view === 'week') d.setDate(d.getDate() + delta * 7);
		else d.setDate(d.getDate() + delta);
		currentDate = d;
		handleNavigate();
	}

	function goToToday() {
		currentDate = new Date();
		handleNavigate();
	}

	$: defaultCalendarId = calendars.find((c) => c.is_default)?.id || calendars[0]?.id || '';

	$: headerText =
		view === 'day'
			? `${DAY_NAMES[currentDate.getDay()]}, ${MONTH_NAMES[currentDate.getMonth()]} ${currentDate.getDate()}, ${currentDate.getFullYear()}`
			: `${MONTH_NAMES[currentDate.getMonth()]} ${currentDate.getFullYear()}`;

	async function openLinkedEvent(id: string | null) {
		if (!id) {
			showEventModal = false;
			return;
		}
		try {
			const event = await getCalendarEventById(localStorage.token, id);
			if ($pageUrl.searchParams.get('event') !== id) return;
			currentDate = new Date(event.start_at / 1e6);
			occurrenceStart = event.start_at;
			editEvent = event;
			defaultStartAt = null;
			showEventModal = true;
			await refresh();
		} catch (error) {
			if ($pageUrl.searchParams.get('event') === id) toast.error(String(error));
		}
	}

	function closeLinkedEvent() {
		if (!$pageUrl.searchParams.has('event')) return;
		const url = new URL($pageUrl);
		url.searchParams.delete('event');
		void goto(url, { replaceState: true, noScroll: true, keepFocus: true, state: {} });
	}

	$: if (loaded) void openLinkedEvent($pageUrl.searchParams.get('event'));

	// Loads on mount and again whenever the tab is shown, so changes made elsewhere appear.
	$: if (loaded && $active) void refresh();

	onMount(async () => {
		if (
			!$config?.features?.enable_calendar ||
			($user?.role !== 'admin' && !$user?.permissions?.features?.calendar)
		) {
			goto('/');
			return;
		}

		await loadCalendars();
		loaded = true;
	});
	import PageTitle from '$lib/components/common/PageTitle.svelte';
</script>

<!-- LICENSE covers this Open WebUI browser-title identifier.
	Do not alter, remove, obscure, or replace it except as LICENSE permits:
	https://docs.openwebui.com/license. -->
<PageTitle title={$i18n.t('Calendar') + ' / ' + $WEBUI_NAME} />

<CalendarEventModal
	bind:show={showEventModal}
	event={editEvent}
	{calendars}
	{defaultCalendarId}
	{defaultStartAt}
	on:close={closeLinkedEvent}
	on:save={() => refresh()}
	on:delete={async () => {
		const date = new Date(occurrenceStart / 1e6);
		await refresh();
		await calendarView?.focusSlot(date);
	}}
/>

<CreateCalendarModal
	bind:show={showCreateCalendarModal}
	calendar={editCalendar}
	on:created={handleCalendarCreated}
/>

<div
	class="@container flex flex-col w-full h-full max-h-full transition-width duration-200 ease-in-out {$showSidebar &&
	!pageTab
		? 'md:max-w-[calc(100%-var(--sidebar-width))]'
		: ''} max-w-full"
>
	{#if loaded}
		<!-- Top Navbar — spans above sidebar and calendar -->
		<nav class="px-1.5 pb-2 md:px-3 drag-region select-none shrink-0">
			<div class="flex items-center gap-0.5 md:gap-1">
				{#if $mobile && !pageTab}
					<div class="{$showSidebar ? 'md:hidden' : ''} flex flex-none items-center self-start">
						<Tooltip
							content={$showSidebar ? $i18n.t('Close Sidebar') : $i18n.t('Open Sidebar')}
							interactive={true}
						>
							<button
								id="sidebar-toggle-button"
								class="cursor-pointer flex rounded-lg hover:bg-base-100 dark:hover:bg-base-850 transition"
								aria-label={$showSidebar ? $i18n.t('Close Sidebar') : $i18n.t('Open Sidebar')}
								on:click={() => showSidebar.set(!$showSidebar)}
							>
								<div class="self-center p-1.5">
									<SidebarIcon className="size-4" />
								</div>
							</button>
						</Tooltip>
					</div>
				{/if}

				<div class="flex w-full flex-wrap items-center">
					<div class="flex items-center gap-0.5 py-1">
						<span class="min-w-fit px-1 text-sm select-none">{headerText}</span>
						<button
							class="p-1 rounded-lg hover:bg-base-50 dark:hover:bg-base-850 transition"
							on:click={() => navigateCalendar(-1)}
							aria-label={$i18n.t('Previous')}
						>
							<svg
								xmlns="http://www.w3.org/2000/svg"
								fill="none"
								viewBox="0 0 24 24"
								stroke-width="1.5"
								stroke="currentColor"
								class="size-3.5 text-base-400"
								><path
									stroke-linecap="round"
									stroke-linejoin="round"
									d="M15.75 19.5 8.25 12l7.5-7.5"
								/></svg
							>
						</button>
						<button
							class="p-1 rounded-lg hover:bg-base-50 dark:hover:bg-base-850 transition"
							on:click={() => navigateCalendar(1)}
							aria-label={$i18n.t('Next')}
						>
							<svg
								xmlns="http://www.w3.org/2000/svg"
								fill="none"
								viewBox="0 0 24 24"
								stroke-width="1.5"
								stroke="currentColor"
								class="size-3.5 text-base-400"
								><path
									stroke-linecap="round"
									stroke-linejoin="round"
									d="m8.25 4.5 7.5 7.5-7.5 7.5"
								/></svg
							>
						</button>
					</div>

					<div class="ml-auto flex items-center gap-1">
						<Tooltip content={$i18n.t('Calendars')} className="flex @3xl:hidden">
							<button
								class="flex p-1 rounded-lg hover:bg-base-50 dark:hover:bg-base-850 transition text-base-500 hover:text-base-700 dark:hover:text-base-0"
								aria-label={$i18n.t('Calendars')}
								aria-expanded={showCalendarList}
								aria-controls="calendar-list"
								on:click={() => (showCalendarList = !showCalendarList)}
							>
								<CalendarIcon className="size-4" />
							</button>
						</Tooltip>

						<button
							class="hidden sm:inline text-xs px-2 py-1 rounded-lg hover:bg-base-50 dark:hover:bg-base-850 transition text-base-500 hover:text-base-700 dark:hover:text-base-0"
							on:click={goToToday}
						>
							{$i18n.t('Today')}
						</button>

						<Select
							bind:value={view}
							items={[
								{ value: 'day', label: $i18n.t('Day') },
								{ value: 'week', label: $i18n.t('Week') },
								{ value: 'month', label: $i18n.t('Month') }
							]}
							onChange={() => handleNavigate()}
							triggerClass="relative flex items-center gap-1 px-2 py-1 rounded-lg text-xs text-base-500 transition hover:bg-base-50 hover:text-base-700 dark:hover:bg-base-850 dark:hover:text-base-0"
							contentClass="rounded-xl w-28 p-1 border border-base-100 dark:border-base-800 bg-base-0 dark:bg-base-850 dark:text-base-0 shadow-lg"
							align="end"
						>
							<svelte:fragment slot="trigger" let:selectedLabel>
								<span
									class="inline-flex h-input px-0.5 outline-hidden bg-transparent truncate line-clamp-1"
								>
									{selectedLabel}
								</span>
								<ChevronDown className="size-3.5" strokeWidth="2.5" />
							</svelte:fragment>

							<svelte:fragment slot="item" let:item let:selected>
								{item.label}
								<div class="ml-auto {selected ? '' : 'invisible'}">
									<Check />
								</div>
							</svelte:fragment>
						</Select>

						<button
							class="ml-1 rounded-lg bg-base-50 px-2.5 py-1 text-xs text-base-900 transition ring-1 ring-base-200 hover:bg-base-100 dark:bg-base-850 dark:text-base-100 dark:ring-base-800 dark:hover:bg-base-800"
							on:click={handleNewEvent}
						>
							{$i18n.t('Create')}
						</button>
					</div>
				</div>
			</div>
		</nav>

		<div class="flex flex-1 min-h-0">
			<!-- Sidebar -->
			<div
				id="calendar-list"
				class="{showCalendarList
					? 'flex w-full @3xl:w-56'
					: 'hidden w-56'} @3xl:flex flex-col shrink-0 pr-1.5 pl-3 overflow-y-auto"
			>
				<CalendarSidebar
					{calendars}
					{visibleCalendarIds}
					{currentDate}
					onToggle={toggleCalendar}
					onCreateCalendar={handleCreateCalendar}
					onEditCalendar={handleEditCalendar}
					onDeleteCalendar={handleDeleteCalendar}
					onDateSelect={handleDateSelect}
				/>
			</div>

			<!-- Calendar -->
			<div class="{showCalendarList ? 'hidden @3xl:flex' : 'flex'} flex-1 flex-col min-h-0">
				<CalendarView
					bind:this={calendarView}
					{events}
					{calendars}
					{visibleCalendarIds}
					bind:view
					bind:currentDate
					on:createEvent={handleCreateEvent}
					on:eventClick={handleEventClick}
					on:moveEvent={handleMoveEvent}
					onNavigate={handleNavigate}
				/>
			</div>
		</div>
	{:else}
		<div class="w-full h-full flex justify-center items-center">
			<Spinner className="size-5" />
		</div>
	{/if}
</div>
