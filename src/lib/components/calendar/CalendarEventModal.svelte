<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import DateField from '$lib/components/common/DateField.svelte';
	import { createEventDispatcher, getContext } from 'svelte';
	import { toast } from 'svelte-sonner';

	import Modal from '$lib/components/common/Modal.svelte';
	import DeleteConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';

	import type { CalendarModel, CalendarEventModel, CalendarEventForm } from '$lib/apis/calendar';
	import {
		createCalendarEvent,
		updateCalendarEvent,
		deleteCalendarEvent
	} from '$lib/apis/calendar';

	const i18n = getContext('i18n');
	const dispatch = createEventDispatcher();

	export let show = false;
	export let event: CalendarEventModel | null = null;
	export let calendars: CalendarModel[] = [];
	export let defaultCalendarId: string = '';
	export let defaultStartAt: number | null = null;

	function close() {
		show = false;
		dispatch('close');
	}

	// Events in a subscribed calendar come from its link alone; a calendar shared to view can't be changed.
	$: eventCalendar = event ? calendars.find((c) => c.id === event?.calendar_id) : undefined;
	$: subscribed = !!eventCalendar?.data?.source && eventCalendar.data.source.type !== 'caldav';
	$: readOnly = !!eventCalendar && (subscribed || !eventCalendar.write_access);

	let title = '';
	let description = '';
	let calendarId = '';
	let startDate = '';
	let startTime = '';
	let endDate = '';
	let endDayOffset = 0;
	let overnight = false;
	let endTime = '';
	let allDay = false;
	let location = '';
	let alertMinutes: number = 10;
	let repeatFrequency = '';
	let loading = false;
	let showDeleteConfirmDialog = false;

	const REPEAT_RRULE_MAP: Record<string, string> = {
		daily: 'FREQ=DAILY',
		weekdays: 'FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR',
		weekly: 'FREQ=WEEKLY',
		monthly: 'FREQ=MONTHLY',
		yearly: 'FREQ=YEARLY'
	};

	// The reminder choices, in minutes before the event. Any other value, such as one a model
	// set, is listed too.
	const REMINDER_MINUTES = [-1, 0, 5, 10, 15, 30, 60, 120, 1440, 2880, 10080];

	function formatReminder(minutes: number): string {
		const [unit, size] =
			minutes % 10080 === 0
				? ['week', 10080]
				: minutes % 1440 === 0
					? ['day', 1440]
					: minutes % 60 === 0
						? ['hour', 60]
						: ['minute', 1];
		return $i18n.t('{{time}} before', {
			time: new Intl.NumberFormat($i18n.language, {
				style: 'unit',
				unit,
				unitDisplay: 'long'
			}).format(minutes / size)
		});
	}

	function getRepeatRrule(): string | undefined {
		return REPEAT_RRULE_MAP[repeatFrequency] || undefined;
	}

	function parseRepeatFromRrule(rrule: string | null): string {
		if (!rrule) return '';
		const normalized = rrule
			.toUpperCase()
			.replace(/\s/g, '')
			.replace(/^RRULE:/, '');
		for (const [key, value] of Object.entries(REPEAT_RRULE_MAP)) {
			if (normalized === value) return key;
		}
		return 'custom';
	}

	const NS = 1_000_000;

	function nsToDateStr(ns: number): string {
		const d = new Date(ns / NS);
		const year = d.getFullYear();
		const month = String(d.getMonth() + 1).padStart(2, '0');
		const day = String(d.getDate()).padStart(2, '0');
		return `${year}-${month}-${day}`;
	}

	function nsToTimeStr(ns: number): string {
		return new Date(ns / NS).toTimeString().slice(0, 5);
	}

	function dateTimeToNs(dateStr: string, timeStr: string): number {
		return new Date(`${dateStr}T${timeStr || '00:00'}`).getTime() * NS;
	}

	function endsPastMidnight(): boolean {
		return !allDay && endTime < startTime;
	}

	function reset() {
		if (event) {
			title = event.title;
			description = event.description || '';
			calendarId = event.calendar_id;
			startDate = nsToDateStr(event.start_at);
			startTime = nsToTimeStr(event.start_at);
			endDate = event.end_at ? nsToDateStr(event.end_at) : '';
			endTime = event.end_at ? nsToTimeStr(event.end_at) : '';
			allDay = event.all_day;
			location = event.location || '';
			alertMinutes = event.meta?.alert_minutes ?? 10;
			repeatFrequency = parseRepeatFromRrule(event.rrule);
		} else {
			title = '';
			description = '';
			calendarId = defaultCalendarId || (calendars.length > 0 ? calendars[0].id : '');
			if (defaultStartAt) {
				startDate = nsToDateStr(defaultStartAt);
				startTime = nsToTimeStr(defaultStartAt);
				const endNs = defaultStartAt + 60 * 60 * 1000 * NS;
				endDate = nsToDateStr(endNs);
				endTime = nsToTimeStr(endNs);
			} else {
				const now = new Date();
				startDate = nsToDateStr(now.getTime() * NS);
				startTime = now.toTimeString().slice(0, 5);
				const later = new Date(now.getTime() + 60 * 60 * 1000);
				endDate = nsToDateStr(later.getTime() * NS);
				endTime = later.toTimeString().slice(0, 5);
			}
			allDay = false;
			location = '';
			alertMinutes = 10;
			repeatFrequency = '';
		}
		endDayOffset = endDate
			? Math.round(
					(dateTimeToNs(endDate, '12:00') - dateTimeToNs(startDate, '12:00')) /
						(24 * 60 * 60 * 1000 * NS)
				)
			: 0;
		overnight = endDayOffset === 1 && endsPastMidnight();
	}

	$: if (show) reset();

	const submitHandler = async () => {
		if (!startDate) {
			toast.error($i18n.t('Date is required'));
			return;
		}

		loading = true;
		try {
			const startNs = dateTimeToNs(startDate, allDay ? '00:00' : startTime);
			const endDays = endsPastMidnight() ? Math.max(endDayOffset, 1) : overnight ? 0 : endDayOffset;
			const shiftedEndDate = endDate
				? nsToDateStr(dateTimeToNs(startDate, '12:00') + endDays * 24 * 60 * 60 * 1000 * NS)
				: '';
			let endNs = shiftedEndDate
				? dateTimeToNs(shiftedEndDate, allDay ? '23:59' : endTime)
				: undefined;
			if (endNs !== undefined && endNs < startNs) {
				const duration =
					event?.end_at && event.end_at > event.start_at ? event.end_at - event.start_at : 0;
				endNs = startNs + duration;
			}

			if (event && !event.meta?.automation_id) {
				const result = await updateCalendarEvent(getAccessToken(), event.id, {
					calendar_id: calendarId,
					title: title.trim(),
					description: description.trim() || null,
					start_at: startNs,
					end_at: endNs,
					all_day: allDay,
					rrule: repeatFrequency === 'custom' ? undefined : (getRepeatRrule() ?? null),
					location: location.trim() || null,
					meta: { alert_minutes: alertMinutes }
				});
				if (result) {
					toast.success($i18n.t('Event updated'));
					dispatch('save', result);
					close();
				}
			} else {
				const form: CalendarEventForm = {
					calendar_id: calendarId,
					title: title.trim(),
					description: description.trim() || undefined,
					start_at: startNs,
					end_at: endNs,
					all_day: allDay,
					rrule: getRepeatRrule(),
					location: location.trim() || undefined,
					meta: { alert_minutes: alertMinutes }
				};
				const result = await createCalendarEvent(getAccessToken(), form);
				if (result) {
					toast.success($i18n.t('Event created'));
					dispatch('save', result);
					close();
				}
			}
		} catch (err) {
			toast.error(`${err}`);
		} finally {
			loading = false;
		}
	};

	const deleteHandler = async () => {
		if (!event || event.meta?.automation_id) return;
		loading = true;
		try {
			await deleteCalendarEvent(getAccessToken(), event.id);
			toast.success($i18n.t('Event deleted'));
			dispatch('delete', event);
			close();
		} catch (err) {
			toast.error(`${err}`);
		} finally {
			loading = false;
		}
	};
</script>

<Modal ariaLabel={title || $i18n.t('Event')} size="md" bind:show onRequestClose={close}>
	<form on:submit|preventDefault={submitHandler}>
		<fieldset disabled={readOnly} class="contents">
			<div class="dark:text-base-100 px-4 pt-3 pb-1">
				<input
					class="w-full text-base bg-transparent outline-hidden placeholder:text-base-300 dark:placeholder:text-base-700"
					type="text"
					bind:value={title}
					required
					pattern=".*\S.*"
					placeholder={$i18n.t('Event title')}
					aria-label={$i18n.t('Event title')}
				/>
			</div>

			<div class="px-4 pb-2 flex flex-col gap-2.5">
				<!-- Calendar -->
				<div>
					<div id="event-calendar-label" class="mb-1 text-xs text-base-500">
						{$i18n.t('Calendar')}
					</div>
					<select
						aria-labelledby="event-calendar-label"
						class="w-full text-sm bg-transparent outline-hidden cursor-pointer"
						bind:value={calendarId}
					>
						{#each calendars.filter((c) => c.id !== '__scheduled_tasks__' && ((c.write_access && (!c.data?.source || c.data.source.type === 'caldav')) || c.id === calendarId)) as cal (cal.id)}
							<option value={cal.id}>{cal.name}</option>
						{/each}
					</select>
				</div>

				<!-- Date / Time -->
				<div>
					<div class="mb-1 text-xs text-base-500">{$i18n.t('When')}</div>
					<div class="flex items-center gap-2 text-sm flex-wrap">
						<DateField
							bind:value={startDate}
							ariaLabel={$i18n.t('Start date')}
							className="bg-transparent outline-hidden"
						/>
						{#if !allDay}
							<input
								type="time"
								class="bg-transparent outline-hidden dark:scheme-dark"
								bind:value={startTime}
								aria-label={$i18n.t('Start time')}
							/>
							<span class="text-base-300 dark:text-base-600">–</span>
							<input
								type="time"
								class="bg-transparent outline-hidden dark:scheme-dark"
								bind:value={endTime}
								aria-label={$i18n.t('End time')}
							/>
						{/if}
						<label class="flex items-center gap-1.5 cursor-pointer text-xs text-base-400 ms-auto">
							<input type="checkbox" class="accent-blue-500" bind:checked={allDay} />
							{$i18n.t('All day')}
						</label>
					</div>
				</div>

				<!-- Location -->
				<div>
					<div id="event-location-label" class="mb-1 text-xs text-base-500">
						{$i18n.t('Location')}
					</div>
					<input
						aria-labelledby="event-location-label"
						class="w-full text-sm bg-transparent outline-hidden placeholder:text-base-300 dark:placeholder:text-base-700"
						placeholder={$i18n.t('Add location')}
						bind:value={location}
					/>
				</div>

				<!-- Reminder -->
				<div>
					<div id="event-reminder-label" class="mb-1 text-xs text-base-500">
						{$i18n.t('Reminder')}
					</div>
					<select
						aria-labelledby="event-reminder-label"
						class="w-full text-sm bg-transparent outline-hidden cursor-pointer"
						bind:value={alertMinutes}
					>
						<option value={-1}>{$i18n.t('None')}</option>
						<option value={0}>{$i18n.t('At time of event')}</option>
						<option value={5}>{$i18n.t('5 minutes before')}</option>
						<option value={10}>{$i18n.t('10 minutes before')}</option>
						<option value={15}>{$i18n.t('15 minutes before')}</option>
						<option value={30}>{$i18n.t('30 minutes before')}</option>
						<option value={60}>{$i18n.t('1 hour before')}</option>
						<option value={120}>{$i18n.t('2 hours before')}</option>
						<option value={1440}>{$i18n.t('1 day before')}</option>
						<option value={2880}>{$i18n.t('2 days before')}</option>
						<option value={10080}>{$i18n.t('1 week before')}</option>
						{#if alertMinutes > 0 && !REMINDER_MINUTES.includes(alertMinutes)}
							<option value={alertMinutes}>{formatReminder(alertMinutes)}</option>
						{/if}
					</select>
				</div>

				<!-- Repeat -->
				<div>
					<div id="event-repeat-label" class="mb-1 text-xs text-base-500">{$i18n.t('Repeat')}</div>
					<select
						aria-labelledby="event-repeat-label"
						class="w-full text-sm bg-transparent outline-hidden cursor-pointer"
						bind:value={repeatFrequency}
					>
						<option value="">{$i18n.t('No Repeat')}</option>
						<option value="daily">{$i18n.t('Daily')}</option>
						<option value="weekdays">{$i18n.t('Monday – Friday')}</option>
						<option value="weekly">{$i18n.t('Weekly')}</option>
						<option value="monthly">{$i18n.t('Monthly')}</option>
						<option value="yearly">{$i18n.t('Yearly')}</option>
						{#if repeatFrequency === 'custom'}
							<option value="custom">{$i18n.t('Custom')}</option>
						{/if}
					</select>
				</div>

				<!-- Description -->
				<div>
					<div id="event-description-label" class="mb-1 text-xs text-base-500">
						{$i18n.t('Description')}
					</div>
					<textarea
						aria-labelledby="event-description-label"
						class="w-full text-sm bg-transparent outline-hidden placeholder:text-base-300 dark:placeholder:text-base-700 resize-none min-h-[4rem]"
						placeholder={$i18n.t('Add description')}
						bind:value={description}
						rows="3"
					></textarea>
				</div>
			</div>
		</fieldset>

		<div class="flex items-center justify-between px-4 pb-3 pt-1 gap-2">
			<div class="flex items-center gap-0.5 flex-1 min-w-0">
				{#if readOnly}
					<div class="text-xs text-base-500 truncate">
						{subscribed
							? $i18n.t('From a subscribed calendar')
							: $i18n.t('Shared with you to view')}
					</div>
				{:else if event && !event.meta?.automation_id}
					<button
						class="flex h-7 shrink-0 items-center justify-center gap-1.5 rounded-lg px-2.5 text-xs font-normal text-base-600 transition hover:bg-base-100 hover:text-base-900 disabled:opacity-60 dark:text-base-400 dark:hover:bg-base-850 dark:hover:text-base-0"
						type="button"
						on:click={() => (showDeleteConfirmDialog = true)}
						disabled={loading}
					>
						{$i18n.t('Delete')}
					</button>
				{/if}
			</div>

			<div class="flex items-center gap-2 shrink-0">
				<button
					class="flex h-7 shrink-0 items-center justify-center gap-1.5 rounded-lg px-2.5 text-xs font-normal text-base-600 transition hover:bg-base-100 hover:text-base-900 disabled:opacity-60 dark:text-base-400 dark:hover:bg-base-850 dark:hover:text-base-0"
					type="button"
					on:click={close}
				>
					{readOnly ? $i18n.t('Close') : $i18n.t('Cancel')}
				</button>
				{#if !readOnly}
					<button
						class="flex h-7 shrink-0 items-center justify-center gap-1.5 rounded-lg bg-base-900 px-2.5 text-xs font-normal text-base-0 transition hover:bg-base-1000 disabled:opacity-60 dark:bg-base-100 dark:text-base-900 dark:hover:bg-base-0 disabled:cursor-not-allowed"
						type="submit"
						disabled={loading}
					>
						{event && !event.meta?.automation_id ? $i18n.t('Save') : $i18n.t('Create')}
						{#if loading}
							<span class="shrink-0"><Spinner className="size-3" /></span>
						{/if}
					</button>
				{/if}
			</div>
		</div>
	</form>
</Modal>

<DeleteConfirmDialog
	bind:show={showDeleteConfirmDialog}
	title={$i18n.t('Delete Event')}
	message={$i18n.t('This action cannot be undone. Do you wish to continue?')}
	on:confirm={deleteHandler}
/>
