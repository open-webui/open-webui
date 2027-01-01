<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import { createEventDispatcher, getContext } from 'svelte';
	import { toast } from 'svelte-sonner';

	import Modal from '$lib/components/common/Modal.svelte';
	import XMark from '$lib/components/icons/XMark.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import ConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import Switch from '$lib/components/common/Switch.svelte';
	import AccessButton from '$lib/components/common/AccessButton.svelte';
	import AccessControlModal from '$lib/components/workspace/common/AccessControlModal.svelte';

	import { config, user } from '$lib/stores';
	import { copyToClipboard, safeColor } from '$lib/utils';
	import {
		createCalendar,
		updateCalendar,
		subscribeCalendar,
		refreshCalendar,
		importCalendarFile,
		publishCalendar,
		unpublishCalendar,
		getPublishedCalendarUrl,
		updateCalendarAccessGrants,
		updateCalDAVPassword,
		type CalendarModel
	} from '$lib/apis/calendar';

	const i18n = getContext('i18n');
	const dispatch = createEventDispatcher();

	export let show = false;
	export let calendar: CalendarModel | null = null;
	// A new calendar from an iCal link instead of an empty one.
	export let subscribe = false;

	let name = '';
	let color = '#3b82f6';
	let url = '';
	let loading = false;
	let showDeleteConfirm = false;
	let showAccessControlModal = false;
	let accessGrants: any[] = [];
	let importInput: HTMLInputElement;
	let password = '';
	let changingPassword = false;

	$: isOwner = !!calendar && calendar.user_id === $user?.id;
	$: source = calendar?.data?.source ?? null;
	$: caldav = source?.type === 'caldav';
	$: publishToken = calendar?.data?.publish?.token ?? null;
	$: publishedUrl =
		calendar && publishToken ? getPublishedCalendarUrl(calendar.id, publishToken) : '';

	const PRESET_COLORS = [
		'#3b82f6', // blue
		'#ef4444', // red
		'#22c55e', // green
		'#f59e0b', // amber
		'#8b5cf6', // violet
		'#ec4899', // pink
		'#06b6d4', // cyan
		'#f97316' // orange
	];

	function reset() {
		name = calendar?.name ?? '';
		color = calendar?.color || '#3b82f6';
		url = '';
		password = '';
		changingPassword = false;
		loading = false;
	}

	// Actions on the calendar itself apply at once, like delete, and the list reloads.
	async function run(action: (id: string) => Promise<CalendarModel | null>) {
		if (!calendar) return;
		loading = true;
		try {
			const result = await action(calendar.id);
			if (result) {
				calendar = result;
				dispatch('created', result);
			}
		} catch (err) {
			toast.error(`${err}`);
		} finally {
			loading = false;
		}
	}

	async function handleImport(e: Event) {
		const file = (e.target as HTMLInputElement).files?.[0];
		importInput.value = '';
		if (!file || !calendar) return;
		loading = true;
		try {
			const result = await importCalendarFile(getAccessToken(), calendar.id, file);
			// $i18n.t('Imported {{count}} events')
			toast.success($i18n.t('Imported {{count}} events', { count: result.count }));
			dispatch('created', calendar);
		} catch (err) {
			toast.error(`${err}`);
		} finally {
			loading = false;
		}
	}

	$: if (show) reset();

	const submitHandler = async () => {
		const subscribing = subscribe && !calendar;
		if (subscribing ? !url.trim() : !name.trim()) {
			toast.error(subscribing ? $i18n.t('Link is required') : $i18n.t('Name is required'));
			return;
		}

		loading = true;
		try {
			const form = { name: name.trim(), color };
			const result = subscribing
				? await subscribeCalendar(getAccessToken(), { ...form, url: url.trim() })
				: calendar
					? await updateCalendar(getAccessToken(), calendar.id, form)
					: await createCalendar(getAccessToken(), form);
			if (result) {
				toast.success(calendar ? $i18n.t('Saved') : $i18n.t('Calendar created'));
				dispatch('created', result);
				show = false;
			}
		} catch (err) {
			toast.error(`${err}`);
		} finally {
			loading = false;
		}
	};
</script>

<Modal
	ariaLabel={calendar
		? $i18n.t('Edit')
		: subscribe
			? $i18n.t('Subscribe to calendar')
			: $i18n.t('New Calendar')}
	size="sm"
	bind:show
>
	<div>
		<!-- Header -->
		<div class="flex justify-between items-center dark:text-base-100 px-4 pt-3 pb-1">
			<h3 class="text-sm font-medium">
				{calendar
					? $i18n.t('Edit')
					: subscribe
						? $i18n.t('Subscribe to calendar')
						: $i18n.t('New Calendar')}
			</h3>
			{#if calendar && isOwner && !calendar.is_system}
				<AccessButton
					className="ms-auto"
					on:click={() => {
						accessGrants = structuredClone(calendar?.access_grants ?? []);
						showAccessControlModal = true;
					}}
				/>
			{/if}
			<button
				class="self-center shrink-0 ms-2"
				aria-label={$i18n.t('Close')}
				on:click={() => (show = false)}
			>
				<XMark className="size-4" />
			</button>
		</div>

		<!-- Form -->
		<div class="px-4 pb-2 flex flex-col gap-3">
			{#if subscribe && !calendar}
				<div>
					<label for="calendar-url" class="block mb-1 text-xs text-base-500"
						>{$i18n.t('iCal link')}</label
					>
					<input
						id="calendar-url"
						class="w-full text-sm bg-transparent outline-hidden placeholder:text-base-300 dark:placeholder:text-base-700"
						type="url"
						bind:value={url}
						placeholder="https://… .ics"
						on:keydown={(e) => {
							if (e.isComposing || e.keyCode === 229) return;
							if (e.key === 'Enter') submitHandler();
						}}
					/>
				</div>
			{/if}

			<!-- Name -->
			<div>
				<label for="calendar-name" class="block mb-1 text-xs text-base-500">{$i18n.t('Name')}</label
				>
				<input
					id="calendar-name"
					class="w-full text-sm bg-transparent outline-hidden placeholder:text-base-300 dark:placeholder:text-base-700"
					type="text"
					bind:value={name}
					placeholder={subscribe && !calendar
						? $i18n.t('Name from the calendar')
						: $i18n.t('Calendar name')}
					on:keydown={(e) => {
						if (e.isComposing || e.keyCode === 229) return;
						if (e.key === 'Enter') submitHandler();
					}}
				/>
			</div>

			<!-- Color -->
			<div>
				<div class="mb-1 text-xs text-base-500">{$i18n.t('Color')}</div>
				<div
					class="flex items-center gap-2 flex-wrap"
					role="radiogroup"
					aria-label={$i18n.t('Color')}
				>
					{#each PRESET_COLORS as c}
						<button
							role="radio"
							aria-checked={color === c}
							class="size-6 rounded-full transition-all border-2 {color === c
								? 'border-base-800 dark:border-base-0 scale-110'
								: 'border-transparent hover:scale-110'}"
							style="background-color: {c};"
							on:click={() => (color = c)}
							aria-label={c}
						/>
					{/each}

					<label
						class="size-6 rounded-full overflow-hidden cursor-pointer border-2 transition-all {!PRESET_COLORS.includes(
							color
						)
							? 'border-base-800 dark:border-base-0 scale-110'
							: 'border-transparent hover:scale-110'}"
						style="background-color: {safeColor(color) || '#3b82f6'};"
						title={$i18n.t('Custom color')}
					>
						<input
							type="color"
							bind:value={color}
							aria-label={$i18n.t('Custom color')}
							class="opacity-0 w-0 h-0 absolute"
						/>
					</label>
				</div>
			</div>

			{#if source}
				<!-- Subscription or CalDAV account -->
				<div>
					<div class="mb-1 text-xs text-base-500">
						{caldav ? $i18n.t('CalDAV calendar') : $i18n.t('Subscribed from')}
					</div>
					{#if source.url}
						<div class="text-sm truncate" title={source.url}>{source.url}</div>
					{/if}
					{#if source.username}
						<div class="text-xs text-base-500 truncate">{source.username}</div>
					{/if}
					<div class="flex items-center gap-2 mt-2">
						<div class="min-w-0 flex-1 text-xs {source.error ? 'text-red-500' : 'text-base-500'}">
							{#if source.error}
								{source.error}
							{:else if source.synced_at}
								{$i18n.t('Updated {{time}}', {
									time: new Date(source.synced_at / 1e6).toLocaleString($i18n.language)
								})}
							{/if}
						</div>
						{#if isOwner && caldav && $config?.features?.enable_calendar_caldav}
							<button
								class="shrink-0 text-xs text-base-500 transition hover:text-base-700 disabled:opacity-60 dark:text-base-400 dark:hover:text-base-200"
								type="button"
								disabled={loading}
								aria-expanded={changingPassword}
								on:click={() => (changingPassword = !changingPassword)}
							>
								{$i18n.t('Change password')}
							</button>
						{/if}
						{#if isOwner && $config?.features?.[caldav ? 'enable_calendar_caldav' : 'enable_calendar_subscriptions']}
							<button
								class="shrink-0 text-xs text-base-500 transition hover:text-base-700 disabled:opacity-60 dark:text-base-400 dark:hover:text-base-200"
								type="button"
								disabled={loading}
								on:click={() => run((id) => refreshCalendar(getAccessToken(), id))}
							>
								{$i18n.t('Refresh now')}
							</button>
						{/if}
					</div>
					{#if changingPassword}
						<input
							class="mt-2 w-full text-sm bg-transparent outline-hidden placeholder:text-base-300 dark:placeholder:text-base-700"
							type="password"
							autocomplete="new-password"
							bind:value={password}
							aria-label={$i18n.t('Password')}
							placeholder={$i18n.t('New password, then Enter')}
							on:keydown={(e) => {
								if (e.isComposing || e.keyCode === 229) return;
								if (e.key === 'Enter' && password) {
									run((id) => updateCalDAVPassword(getAccessToken(), id, password)).then(() => {
										password = '';
										changingPassword = false;
									});
								}
							}}
						/>
					{/if}
				</div>
			{:else if calendar && !calendar.is_system}
				<!-- Import -->
				<div class="flex items-center gap-2">
					<div class="min-w-0 flex-1 text-xs text-base-500">
						{$i18n.t('Copy the events of an .ics file into this calendar.')}
					</div>
					<input
						bind:this={importInput}
						type="file"
						accept=".ics,text/calendar"
						class="hidden"
						on:change={handleImport}
					/>
					<button
						class="shrink-0 text-xs text-base-500 transition hover:text-base-700 disabled:opacity-60 dark:text-base-400 dark:hover:text-base-200"
						type="button"
						disabled={loading}
						on:click={() => importInput.click()}
					>
						{$i18n.t('Import .ics')}
					</button>
				</div>
			{/if}

			{#if calendar && isOwner && !calendar.is_system && !source && (publishToken || $config?.features?.enable_calendar_publishing)}
				<!-- Publish -->
				<div>
					<div class="flex items-center gap-2">
						<div class="min-w-0 flex-1">
							<div id="calendar-publish-label" class="text-xs text-base-500">
								{$i18n.t('Publish calendar')}
							</div>
							<div class="text-xs text-base-400 dark:text-base-500">
								{$i18n.t('Anyone with the link can see this calendar’s events.')}
							</div>
						</div>
						<Switch
							state={!!publishToken}
							disabled={loading}
							ariaLabelledbyId="calendar-publish-label"
							on:change={(e) =>
								run((id) =>
									e.detail
										? publishCalendar(getAccessToken(), id)
										: unpublishCalendar(getAccessToken(), id)
								)}
						/>
					</div>
					{#if publishToken}
						<input
							class="mt-1.5 w-full text-xs text-base-600 dark:text-base-400 bg-transparent outline-hidden truncate"
							type="text"
							readonly
							value={publishedUrl}
							aria-label={$i18n.t('iCal link')}
							on:focus={(e) => e.currentTarget.select()}
						/>
						<div class="flex items-center gap-3 mt-1">
							<button
								class="shrink-0 text-xs text-base-500 transition hover:text-base-700 disabled:opacity-60 dark:text-base-400 dark:hover:text-base-200"
								type="button"
								on:click={async () => {
									if (await copyToClipboard(publishedUrl)) toast.success($i18n.t('Copied'));
								}}
							>
								{$i18n.t('Copy')}
							</button>
							<a
								class="shrink-0 text-xs text-base-500 transition hover:text-base-700 disabled:opacity-60 dark:text-base-400 dark:hover:text-base-200"
								href={publishedUrl.replace(/^https?:/, 'webcal:')}
							>
								{$i18n.t('Open in Calendar')}
							</a>
							<button
								class="shrink-0 text-xs text-base-500 transition hover:text-base-700 disabled:opacity-60 dark:text-base-400 dark:hover:text-base-200"
								type="button"
								disabled={loading}
								on:click={() => run((id) => publishCalendar(getAccessToken(), id))}
							>
								{$i18n.t('Reset link')}
							</button>
						</div>
					{/if}
				</div>
			{/if}
		</div>

		<!-- Bottom toolbar -->
		<div class="flex items-center px-4 pb-3.5 pt-2 gap-2">
			{#if calendar && !calendar.is_default && !calendar.is_system}
				<button
					class="flex h-7 shrink-0 items-center justify-center gap-1.5 rounded-lg px-2.5 text-xs font-normal text-base-600 transition hover:bg-base-100 hover:text-base-900 disabled:opacity-60 dark:text-base-400 dark:hover:bg-base-850 dark:hover:text-base-0"
					type="button"
					on:click={() => (showDeleteConfirm = true)}
					disabled={loading}
				>
					{$i18n.t('Delete')}
				</button>
			{/if}
			<button
				class="ms-auto flex h-7 shrink-0 items-center justify-center gap-1.5 rounded-lg px-2.5 text-xs font-normal text-base-600 transition hover:bg-base-100 hover:text-base-900 disabled:opacity-60 dark:text-base-400 dark:hover:bg-base-850 dark:hover:text-base-0"
				type="button"
				on:click={() => (show = false)}
			>
				{$i18n.t('Cancel')}
			</button>
			<button
				class="flex h-7 shrink-0 items-center justify-center gap-1.5 rounded-lg bg-base-900 px-2.5 text-xs font-normal text-base-0 transition hover:bg-base-1000 disabled:opacity-60 dark:bg-base-100 dark:text-base-900 dark:hover:bg-base-0 disabled:cursor-not-allowed"
				on:click={submitHandler}
				type="button"
				disabled={loading}
			>
				{calendar ? $i18n.t('Save') : subscribe ? $i18n.t('Subscribe') : $i18n.t('Create')}
				{#if loading}
					<span class="shrink-0"><Spinner className="size-3" /></span>
				{/if}
			</button>
		</div>
	</div>
</Modal>

{#if calendar}
	<!-- A subscribed calendar's events come from its link, so it can only be shared to read. -->
	<AccessControlModal
		bind:show={showAccessControlModal}
		bind:accessGrants
		accessRoles={source && !caldav ? ['read'] : ['read', 'write']}
		sharePublic={$user?.permissions?.sharing?.public_calendars || $user?.role === 'admin'}
		shareUsers={($user?.permissions?.access_grants?.allow_users ?? true) || $user?.role === 'admin'}
		allowGroups={($user?.permissions?.access_grants?.allow_groups ?? true) ||
			$user?.role === 'admin'}
		onChange={() => run((id) => updateCalendarAccessGrants(getAccessToken(), id, accessGrants))}
	/>
{/if}

<!-- $i18n.t('Delete calendar') -->
<ConfirmDialog
	bind:show={showDeleteConfirm}
	title={$i18n.t('Delete Calendar')}
	message={caldav
		? $i18n.t(
				'This removes "{{name}}" from Open WebUI. The calendar and its events stay on the server.',
				{ name: calendar?.name ?? '' }
			)
		: $i18n.t(
				'This will permanently delete the calendar "{{name}}" and all its events. This action cannot be undone.',
				{ name: calendar?.name ?? '' }
			)}
	confirmLabel={$i18n.t('Delete')}
	onConfirm={() => {
		dispatch('delete', calendar?.id);
		show = false;
	}}
/>
