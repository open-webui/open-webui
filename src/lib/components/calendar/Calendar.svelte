<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import { safeColor } from '$lib/utils';
	import { getPageContext } from '$lib/utils/page';
	const { goto, url: pageUrl, tab: pageTab, active } = getPageContext();

	import { onMount, getContext, tick } from 'svelte';
	import { toast } from 'svelte-sonner';

	import { WEBUI_NAME, config, mobile, showSidebar, user } from '$lib/stores';
	import type { AppLayoutContext } from '$lib/types';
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
	import CalendarMiniMonth from '$lib/components/calendar/CalendarMiniMonth.svelte';
	import CalendarEventModal from '$lib/components/calendar/CalendarEventModal.svelte';
	import CreateCalendarModal from '$lib/components/calendar/CreateCalendarModal.svelte';
	import ConnectCalDAVModal from '$lib/components/calendar/ConnectCalDAVModal.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import SidebarIcon from '$lib/components/icons/Sidebar.svelte';
	import Select from '$lib/components/common/Select.svelte';
	import Dropdown from '$lib/components/common/Dropdown.svelte';
	import DropdownMenu from '$lib/components/common/DropdownMenu.svelte';
	import DropdownSub from '$lib/components/common/DropdownSub.svelte';
	import Check from '$lib/components/icons/Check.svelte';
	import ChevronDown from '$lib/components/icons/ChevronDown.svelte';
	import ChevronRight from '$lib/components/icons/ChevronRight.svelte';
	import Plus from '$lib/components/icons/Plus.svelte';
	import Link from '$lib/components/icons/Link.svelte';

	const i18n = getContext<typeof import('$lib/i18n').default>('i18n');
	const appLayout = getContext<AppLayoutContext | undefined>('appLayout');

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
	let showConnectCalDAVModal = false;
	let editCalendar: CalendarModel | null = null;
	let subscribeCalendar = false;
	let showMiniMonth = false;
	let calendarsDropdown: Dropdown;

	const menuLabel = 'px-2 pt-1.5 pb-0.5 text-xs text-base-400 dark:text-base-500';
	const iconButton =
		'relative flex size-6.5 shrink-0 items-center justify-center rounded-full border border-base-100 bg-base-50/60 text-base-500 transition-colors hover:bg-base-100 hover:text-base-900 aria-expanded:bg-base-100 aria-expanded:text-base-900 dark:border-base-850 dark:bg-base-850/50 dark:text-base-400 dark:hover:bg-base-850 dark:hover:text-base-0 dark:aria-expanded:bg-base-850 dark:aria-expanded:text-base-0';
	const pillButton =
		'flex h-6.5 shrink-0 items-center gap-1 rounded-full border border-base-100 bg-base-50/60 px-2.5 text-xs text-base-500 transition-colors hover:bg-base-100 hover:text-base-900 aria-expanded:bg-base-100 aria-expanded:text-base-900 dark:border-base-850 dark:bg-base-850/50 dark:text-base-400 dark:hover:bg-base-850 dark:hover:text-base-0 dark:aria-expanded:bg-base-850 dark:aria-expanded:text-base-0';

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
			calendars = (await getCalendars(getAccessToken())) ?? [];
			visibleCalendarIds = new Set(calendars.map((c) => c.id));
		} catch (err) {
			console.error('loadCalendars', err);
			calendars = [];
		}
	}

	async function loadEvents() {
		try {
			const { start, end } = getVisibleRange();
			events = await getCalendarEvents(getAccessToken(), start, end);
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
			const result = await deleteCalendar(getAccessToken(), id);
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
			const href = evt.meta?.chat_id
				? `/c/${evt.meta.chat_id}`
				: `/automations/${evt.meta.automation_id}`;
			if (appLayout?.openPageTab) appLayout.openPageTab({ href, label: evt.title ?? '' });
			else goto(href);
			return;
		}
		occurrenceStart = evt.start_at;
		editEvent = evt.instance_id
			? ((await getCalendarEventById(getAccessToken(), evt.id)) ?? evt)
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
			await updateCalendarEvent(getAccessToken(), event.id, {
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
		showMiniMonth = false;
		currentDate = date;
		view = 'day';
		await tick();
		refresh();
	}

	function handleCreateCalendar(subscribe = false) {
		calendarsDropdown.close();
		editCalendar = null;
		subscribeCalendar = subscribe;
		showCreateCalendarModal = true;
	}

	function handleEditCalendar(cal: CalendarModel) {
		calendarsDropdown.close();
		editCalendar = cal;
		subscribeCalendar = false;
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

	$: hiddenCalendars = calendars.some((c) => !visibleCalendarIds.has(c.id));
	// Only the owner renames, recolors or shares a calendar; one shared with the user is listed with its owner.
	$: ownCalendars = calendars.filter((c) => c.user_id === $user?.id);
	$: editableCalendars = ownCalendars.filter((c) => !c.is_system);

	$: defaultCalendarId = ownCalendars.find((c) => c.is_default)?.id || ownCalendars[0]?.id || '';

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
			const event = await getCalendarEventById(getAccessToken(), id);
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
	subscribe={subscribeCalendar}
	on:created={handleCalendarCreated}
	on:delete={(e) => handleDeleteCalendar(e.detail)}
/>

<ConnectCalDAVModal bind:show={showConnectCalDAVModal} on:created={handleCalendarCreated} />

<div
	class="flex flex-col w-full h-full max-h-full transition-width duration-200 ease-in-out {$showSidebar &&
	!pageTab
		? 'md:max-w-[calc(100%-var(--sidebar-width))]'
		: ''} max-w-full"
>
	{#if loaded}
		<!-- Same row and circle buttons as the list pages (Automations, Workspace). -->
		<nav class="flex h-8 shrink-0 items-center gap-1 px-2.5 drag-region select-none">
			{#if $mobile && !pageTab}
				<div class="{$showSidebar ? 'md:hidden' : ''} flex flex-none items-center">
					<Tooltip content={$showSidebar ? $i18n.t('Close Sidebar') : $i18n.t('Open Sidebar')}>
						<button
							id="sidebar-toggle-button"
							class="flex size-7 items-center justify-center text-base-400 transition"
							aria-label={$showSidebar ? $i18n.t('Close Sidebar') : $i18n.t('Open Sidebar')}
							on:click={() => showSidebar.set(!$showSidebar)}
							type="button"
						>
							<SidebarIcon className="size-4" />
						</button>
					</Tooltip>
				</div>
			{/if}

			<div class="flex min-w-0 flex-1 items-center gap-0.5">
				<Dropdown bind:show={showMiniMonth} align="start" sideOffset={6}>
					<button
						type="button"
						class="flex min-w-0 items-center gap-1 rounded-lg px-1 py-0.5 text-sm transition hover:bg-base-50 dark:hover:bg-base-850"
					>
						<span class="truncate">{headerText}</span>
						<ChevronDown className="size-3 shrink-0 text-base-400" strokeWidth="2.5" />
					</button>

					<div
						slot="content"
						class="w-52 rounded-xl border border-base-100 bg-base-0 p-1.5 shadow-lg dark:border-base-800 dark:bg-base-850 dark:text-base-0"
					>
						<CalendarMiniMonth {currentDate} onDateSelect={handleDateSelect} />
					</div>
				</Dropdown>

				<button
					class="shrink-0 p-1 rounded-lg hover:bg-base-50 dark:hover:bg-base-850 transition"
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
					class="shrink-0 p-1 rounded-lg hover:bg-base-50 dark:hover:bg-base-850 transition"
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

			<div class="flex shrink-0 items-center gap-1">
				<button type="button" class="hidden sm:flex {pillButton}" on:click={goToToday}>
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
					triggerClass={pillButton}
					contentClass="rounded-xl w-28 p-1 border border-base-100 dark:border-base-800 bg-base-0 dark:bg-base-850 dark:text-base-0 shadow-lg"
					align="end"
				>
					<svelte:fragment slot="trigger" let:selectedLabel>
						<span class="truncate">{selectedLabel}</span>
						<ChevronDown className="size-3 shrink-0" strokeWidth="2.5" />
					</svelte:fragment>

					<svelte:fragment slot="item" let:item let:selected>
						{item.label}
						<div class="ms-auto {selected ? '' : 'invisible'}">
							<Check />
						</div>
					</svelte:fragment>
				</Select>

				<!-- Which calendars show is a filter, so it lives behind the same filter circle. -->
				<Dropdown bind:this={calendarsDropdown} align="end">
					<button
						type="button"
						class="{iconButton} {hiddenCalendars ? 'text-base-800 dark:text-base-100' : ''}"
						aria-label={$i18n.t('Calendars')}
						title={$i18n.t('Calendars')}
					>
						<svg
							class="size-3.75"
							viewBox="0 0 16 16"
							fill="none"
							stroke="currentColor"
							stroke-width="1.5"
							stroke-linecap="round"
							aria-hidden="true"><path d="M2.5 4h11M4.5 8h7M6.5 12h3" /></svg
						>
						{#if hiddenCalendars}
							<span
								class="absolute -end-0.5 -top-0.5 size-1.5 rounded-full bg-base-800 dark:bg-base-100"
							></span>
						{/if}
					</button>

					<DropdownMenu slot="content" className="w-52">
						<div class={menuLabel}>{$i18n.t('Calendars')}</div>
						{#each calendars as cal (cal.id)}
							<button
								type="button"
								role="menuitemcheckbox"
								aria-checked={visibleCalendarIds.has(cal.id)}
								on:click={() => toggleCalendar(cal.id)}
							>
								<span
									class="size-2.5 shrink-0 rounded-full"
									style="background-color: {safeColor(cal.color) || '#3b82f6'};"
								></span>
								<span class="min-w-0 flex-1 truncate text-start">{cal.name}</span>
								{#if cal.user_id !== $user?.id && cal.user}
									<span class="max-w-[40%] shrink-0 truncate text-base-400">{cal.user.name}</span>
								{/if}
								{#if cal.data?.source}
									<span
										class="shrink-0 text-base-400"
										title={cal.data.source.type === 'caldav'
											? $i18n.t('CalDAV calendar')
											: $i18n.t('Subscribed calendar')}
									>
										<Link className="size-3" />
									</span>
								{/if}
								{#if visibleCalendarIds.has(cal.id)}<Check className="size-3! shrink-0" />{/if}
							</button>
						{/each}
						<hr class="border-base-50/30 dark:border-base-800/30" />
						{#if editableCalendars.length > 0}
							<DropdownSub
								contentClass="select-none z-50 max-h-80 overflow-y-auto"
								maxWidth={320}
								sideOffset={6}
							>
								<button
									slot="trigger"
									type="button"
									class="flex h-[1.6875rem] w-full cursor-pointer select-none items-center gap-2 rounded-xl px-2 text-start text-[0.8125rem] outline-hidden"
								>
									<span class="min-w-0 flex-1 truncate text-start">{$i18n.t('Edit')}</span>
									<ChevronRight className="size-3.5 shrink-0 text-base-400 rtl:rotate-180" />
								</button>
								{#each editableCalendars as cal (cal.id)}
									<button type="button" on:click={() => handleEditCalendar(cal)}>
										<span
											class="size-2.5 shrink-0 rounded-full"
											style="background-color: {safeColor(cal.color) || '#3b82f6'};"
										></span>
										<span class="min-w-0 flex-1 truncate text-start">{cal.name}</span>
									</button>
								{/each}
							</DropdownSub>
						{/if}
						<button type="button" on:click={() => handleCreateCalendar()}>
							<Plus className="size-3.5" strokeWidth="2" />
							<Tooltip
								as="span"
								content={$i18n.t('New calendar')}
								placement="top-start"
								className="min-w-0 flex-1 truncate text-start"
							>
								{$i18n.t('New calendar')}
							</Tooltip>
						</button>
						{#if $config?.features?.enable_calendar_subscriptions}
							<button type="button" on:click={() => handleCreateCalendar(true)}>
								<Link className="size-3.5" />
								<Tooltip
									as="span"
									content={$i18n.t('Subscribe to calendar…')}
									placement="top-start"
									className="min-w-0 flex-1 truncate text-start"
								>
									{$i18n.t('Subscribe to calendar…')}
								</Tooltip>
							</button>
						{/if}
						{#if $config?.features?.enable_calendar_caldav}
							<button
								type="button"
								on:click={() => {
									calendarsDropdown.close();
									showConnectCalDAVModal = true;
								}}
							>
								<Link className="size-3.5" />
								<Tooltip
									as="span"
									content={$i18n.t('Add CalDAV account…')}
									placement="top-start"
									className="min-w-0 flex-1 truncate text-start"
								>
									{$i18n.t('Add CalDAV account…')}
								</Tooltip>
							</button>
						{/if}
					</DropdownMenu>
				</Dropdown>

				<button
					type="button"
					class={iconButton}
					aria-label={$i18n.t('Create')}
					title={$i18n.t('Create')}
					on:click={handleNewEvent}
				>
					<Plus className="size-3.5" strokeWidth="2" />
				</button>
			</div>
		</nav>

		<div class="flex flex-1 flex-col min-h-0">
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
	{:else}
		<div class="w-full h-full flex justify-center items-center">
			<Spinner className="size-5" />
		</div>
	{/if}
</div>
