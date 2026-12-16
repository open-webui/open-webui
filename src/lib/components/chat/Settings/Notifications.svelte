<script lang="ts">
	import UserSettingRow from './UserSettingRow.svelte';
	import UserSettingSection from './UserSettingSection.svelte';
	import { canUseNotificationTargets } from '$lib/utils/settings-access';
	import { getContext, onMount } from 'svelte';
	import {
		playNotificationSound,
		setNotificationSoundEnabled,
		notificationSoundStyles,
		unlockNotificationAudio,
		type NotificationSoundStyle
	} from '$lib/utils/audio';
	import type { Writable } from 'svelte/store';
	import { toast } from 'svelte-sonner';

	import { config, settings, user } from '$lib/stores';
	import Modal from '$lib/components/common/Modal.svelte';
	import ConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import Switch from '$lib/components/common/Switch.svelte';
	import SettingsSelect from '$lib/components/common/SettingsSelect.svelte';
	import Plus from '$lib/components/icons/Plus.svelte';
	import Play from '$lib/components/icons/Play.svelte';
	import {
		createNotificationTarget,
		deleteNotificationTarget,
		getNotificationEvents,
		getNotificationTargets,
		setDefaultNotificationTarget,
		testNotificationTarget,
		updateNotificationTarget,
		type NotificationTarget
	} from '$lib/apis/notifications';

	const i18n: Writable<any> = getContext('i18n');

	export let saveSettings: Function;

	let notificationEnabled = false;
	let notificationPermission: 'default' | 'granted' | 'denied' | 'unsupported' | null = null;
	let notificationSound = true;
	let notificationSoundType: NotificationSoundStyle = 'chime';
	const previewSound = async () => {
		if (!notificationSound) return;
		setNotificationSoundEnabled(true);
		if (!(await playNotificationSound(notificationSoundType))) {
			toast.error($i18n.t('Unable to play notification sound.'));
			return;
		}
	};
	let targets: NotificationTarget[] = [];
	// Keep dynamically translated event keys visible to i18next-parser.
	// $i18n.t('Chat finished'); $i18n.t('A chat run finished successfully.');
	// $i18n.t('Chat failed'); $i18n.t('A chat run failed.');
	let events: { event: string; label: string; description?: string }[] = [
		{
			event: 'chat.response_completed',
			label: 'Chat finished',
			description: 'A chat run finished successfully.'
		},
		{
			event: 'chat.response_failed',
			label: 'Chat failed',
			description: 'A chat run failed.'
		}
	];
	let loadingTargets = false;
	let savingTarget = false;
	let editingId: string | null = null;
	let formOpen = false;
	let showDeleteConfirm = false;
	let deleteTargetId: string | null = null;
	let form = {
		id: '',
		url: '',
		enabled: true,
		events: [] as string[],
		delivery: 'away' as 'away' | 'always'
	};
	let loadedTargets = false;

	$: canUseWebhooks = canUseNotificationTargets({ user: $user, config: $config });

	$: if (canUseWebhooks && !loadedTargets) {
		void loadTargets();
	}

	const syncNotificationPermission = () => {
		if (window.tether) {
			notificationPermission = null;
			return;
		}
		notificationPermission =
			typeof Notification !== 'undefined' ? Notification.permission : 'unsupported';
	};

	const toggleNotifications = async () => {
		if (notificationEnabled) {
			const permission =
				'Notification' in window ? await Notification.requestPermission() : 'denied';
			syncNotificationPermission();
			if (permission === 'granted') {
				saveSettings({ notificationEnabled });
			} else {
				notificationEnabled = false;
				toast.error(
					$i18n.t(
						'Response notifications cannot be activated as the website permissions have been denied. Please visit your browser settings to grant the necessary access.'
					)
				);
			}
		} else {
			if ($user?.id) {
				localStorage.removeItem(`notification-permission-requested:${$user.id}`);
			}
			saveSettings({ notificationEnabled });
		}
	};

	const loadTargets = async () => {
		if (!canUseWebhooks) {
			return;
		}

		loadingTargets = true;
		loadedTargets = true;
		try {
			const [eventResult, targetResult] = await Promise.allSettled([
				getNotificationEvents(localStorage.token),
				getNotificationTargets(localStorage.token)
			]);

			if (eventResult.status === 'fulfilled' && eventResult.value?.length) {
				events = eventResult.value;
			}
			if (targetResult.status === 'fulfilled') {
				targets = targetResult.value.targets ?? [];
			} else {
				toast.error(`${targetResult.reason}`);
			}
		} catch (error) {
			toast.error(`${error}`);
		} finally {
			loadingTargets = false;
		}
	};

	const openNewTarget = () => {
		editingId = null;
		formOpen = true;
		form = {
			id: '',
			url: '',
			enabled: true,
			events: [],
			delivery: 'away'
		};
	};

	const openEditTarget = (target: NotificationTarget) => {
		editingId = target.id;
		formOpen = true;
		form = {
			id: target.id,
			url: '',
			enabled: target.enabled,
			events: [...target.events],
			delivery: target.delivery
		};
	};

	const toggleFormEvent = (event: string) => {
		form.events = form.events.includes(event)
			? form.events.filter((item) => item !== event)
			: [...form.events, event];
	};

	const saveTarget = async () => {
		savingTarget = true;
		try {
			const id = form.id.trim();
			const payload: Partial<NotificationTarget> = {
				...(id ? { id } : {}),
				type: 'webhook',
				enabled: form.enabled,
				events: form.events,
				delivery: form.delivery,
				...(form.url.trim() ? { config: { url: form.url.trim() } } : {})
			};

			if (editingId) {
				await updateNotificationTarget(localStorage.token, editingId, payload);
			} else {
				await createNotificationTarget(localStorage.token, payload);
			}

			await loadTargets();
			formOpen = false;
			toast.success($i18n.t('Settings saved successfully!'));
		} catch (error) {
			toast.error(`${error}`);
		} finally {
			savingTarget = false;
		}
	};

	const patchTarget = async (target: NotificationTarget, patch: Partial<NotificationTarget>) => {
		try {
			await updateNotificationTarget(localStorage.token, target.id, patch);
			await loadTargets();
		} catch (error) {
			toast.error(`${error}`);
		}
	};

	const sendTest = async (target: NotificationTarget) => {
		try {
			await testNotificationTarget(localStorage.token, target.id);
			toast.success($i18n.t('Test notification sent.'));
		} catch (error) {
			toast.error(`${error}`);
		}
	};

	onMount(async () => {
		notificationEnabled = $settings.notificationEnabled ?? false;
		syncNotificationPermission();
		notificationSound = $settings?.notificationSound ?? true;
		const savedSound = $settings?.notificationSoundType ?? 'chime';
		notificationSoundType = notificationSoundStyles.includes(savedSound) ? savedSound : 'chime';
	});
</script>

<svelte:window on:focus={syncNotificationPermission} />

<div id="tab-notifications" class="flex h-full flex-col text-sm">
	<div class="flex-1 min-h-0 w-full overflow-y-auto scrollbar-hover pe-1.5">
		<UserSettingSection title={$i18n.t('settings.personal.notifications.title')} first>
			<UserSettingRow let:labelId>
				<span slot="label">
					{$i18n.t('settings.personal.notifications.browserNotifications.label')}
				</span>
				<Switch
					ariaLabelledbyId={labelId}
					bind:state={notificationEnabled}
					ariaLabel={$i18n.t('settings.personal.notifications.browserNotifications.label')}
					on:change={toggleNotifications}
				/>
			</UserSettingRow>
			<p class="-mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
				{$i18n.t('Allow browser notifications for completed responses.')}
			</p>
			{#if notificationEnabled && notificationPermission && notificationPermission !== 'granted'}
				<div
					class="-mt-0.5 flex items-center justify-between gap-2 text-[0.6875rem] text-base-500 dark:text-base-400"
				>
					<span>
						{#if notificationPermission === 'default'}
							{$i18n.t('Browser permission is required on this device.')}
						{:else if notificationPermission === 'denied'}
							{$i18n.t('Browser notifications are blocked in your browser settings.')}
						{:else}
							{$i18n.t('Browser notifications are not supported in this browser.')}
						{/if}
					</span>
					{#if notificationPermission === 'default'}
						<button
							type="button"
							class="shrink-0 underline text-base-500 transition-colors hover:text-base-900 dark:text-base-400 dark:hover:text-base-0"
							on:click={async () => {
								if ($user?.id) {
									localStorage.setItem(`notification-permission-requested:${$user.id}`, 'true');
								}
								await Notification.requestPermission();
								syncNotificationPermission();
							}}
						>
							{$i18n.t('Allow')}
						</button>
					{/if}
				</div>
			{/if}

			<UserSettingRow
				description={$i18n.t('settings.personal.notifications.notificationSound.description')}
				let:labelId
			>
				<span slot="label">
					{$i18n.t('settings.personal.notifications.notificationSound.label')}
				</span>
				<Switch
					ariaLabelledbyId={labelId}
					bind:state={notificationSound}
					ariaLabel={$i18n.t('settings.personal.notifications.notificationSound.label')}
					on:change={() => {
						setNotificationSoundEnabled(notificationSound);
						if (notificationSound) void unlockNotificationAudio();
						saveSettings({ notificationSound });
					}}
				/>
			</UserSettingRow>

			{#if notificationSound}
				<UserSettingRow
					label={$i18n.t('settings.personal.notifications.soundStyle.label')}
					description={$i18n.t('settings.personal.notifications.soundStyle.description')}
					let:labelId
				>
					<div class="flex items-center gap-2">
						<SettingsSelect
							id={`${labelId}-control`}
							aria-labelledby={labelId}
							bind:value={notificationSoundType}
							on:change={() => {
								saveSettings({ notificationSoundType });
							}}
						>
							<option value="chime">{$i18n.t('Chime')}</option>
							<option value="soft">{$i18n.t('Soft')}</option>
							<option value="bell">{$i18n.t('Bell')}</option>
							<option value="tap">{$i18n.t('Tap')}</option>
						</SettingsSelect>
						<button
							type="button"
							class="flex h-6 w-6 shrink-0 items-center justify-center rounded-lg text-base-400 transition-colors duration-75 hover:text-base-700 dark:text-base-600 dark:hover:text-base-300"
							aria-label={$i18n.t('Preview notification sound')}
							title={$i18n.t('Preview notification sound')}
							on:click={previewSound}
						>
							<Play className="size-3.5" strokeWidth="2" />
						</button>
					</div>
				</UserSettingRow>
			{/if}

			{#if canUseWebhooks}
				<div class="mt-3 flex items-center justify-between">
					<span class="text-xs text-base-700 dark:text-base-300">
						{$i18n.t('settings.personal.notifications.notificationTargets.label')}
					</span>
					<button
						class="flex h-6 w-6 items-center justify-center rounded-lg text-base-400 transition-colors duration-75 hover:text-base-700 dark:text-base-600 dark:hover:text-base-300"
						type="button"
						on:click={openNewTarget}
						title={$i18n.t('settings.personal.notifications.addNotificationTarget.label')}
						aria-label={$i18n.t('settings.personal.notifications.addNotificationTarget.label')}
					>
						<Plus className="size-3.5" strokeWidth="2" />
					</button>
				</div>

				{#if loadingTargets}
					<p class="text-[0.6875rem] text-base-500 dark:text-base-400">{$i18n.t('Loading...')}</p>
				{:else if !targets.length}
					<p class="text-[0.6875rem] text-base-500 dark:text-base-400">
						{$i18n.t('No notification targets configured.')}
					</p>
				{:else}
					<div class="flex flex-col">
						{#each targets as target, index}
							{@const alertLabels = events
								.filter((event) => target.events.includes(event.event))
								.map((event) => $i18n.t(event.label))
								.join(', ')}
							<div
								class="group/setting-row has-[button[id$=-control]:enabled]:[&_label]:cursor-pointer has-[button[id$=-control]:disabled]:[&_label]:cursor-not-allowed flex items-center gap-3 px-1 py-1.5"
							>
								<div class="min-w-0 flex-1">
									<div class="flex min-w-0 items-center gap-2">
										<label
											for={`notification-${target.id}-control`}
											class="truncate text-[0.71875rem] text-base-800 dark:text-base-200 transition-colors duration-150 group-hover/setting-row:text-base-900 group-focus-within/setting-row:text-base-900 dark:group-hover/setting-row:text-white dark:group-focus-within/setting-row:text-white"
										>
											{target.id}
										</label>
										<span class="shrink-0 text-[0.625rem] text-base-500 dark:text-base-400">
											{$i18n.t('Webhook')}
										</span>
										{#if target.is_default}
											<span class="shrink-0 text-[0.625rem] text-base-500 dark:text-base-400">
												{$i18n.t('Default')}
											</span>
										{/if}
									</div>
									<div
										class="truncate text-[0.625rem] leading-tight text-base-500 dark:text-base-400"
									>
										{target.config?.url_masked}
									</div>
									<div
										class="truncate text-[0.625rem] leading-tight text-base-500 dark:text-base-400"
									>
										{alertLabels || $i18n.t('No chat alerts')}
										{#if target.events.length}
											&middot; {target.delivery === 'away'
												? $i18n.t('Only when away')
												: $i18n.t('Always')}
										{/if}
									</div>
								</div>

								<div class="flex shrink-0 items-center gap-2">
									<button
										class="text-[0.625rem] text-base-400 transition-colors duration-100 hover:text-base-600 dark:hover:text-base-300"
										type="button"
										on:click={() => sendTest(target)}
									>
										{$i18n.t('Send Test')}
									</button>
									{#if !target.is_default}
										<button
											class="text-[0.625rem] text-base-400 transition-colors duration-100 hover:text-base-600 dark:hover:text-base-300"
											type="button"
											on:click={async () => {
												await setDefaultNotificationTarget(localStorage.token, target.id);
												await loadTargets();
											}}
										>
											{$i18n.t('Make Default')}
										</button>
									{/if}
									<button
										class="text-[0.625rem] text-base-400 transition-colors duration-100 hover:text-base-600 dark:hover:text-base-300"
										type="button"
										on:click={() => openEditTarget(target)}
									>
										{$i18n.t('Edit')}
									</button>
									<button
										class="text-[0.625rem] text-base-400 transition-colors duration-100 hover:text-base-600 dark:hover:text-base-300"
										type="button"
										on:click={() => {
											deleteTargetId = target.id;
											showDeleteConfirm = true;
										}}
									>
										{$i18n.t('Remove')}
									</button>
								</div>

								<div class="flex w-9 shrink-0 justify-end">
									<Switch
										id={`notification-${target.id}-control`}
										state={target.enabled}
										ariaLabel={$i18n.t('Enabled')}
										on:change={(event) => patchTarget(target, { enabled: event.detail })}
									/>
								</div>
							</div>
							{#if index < targets.length - 1}
								<hr class="my-1 h-px border-0 bg-base-100/50 dark:bg-base-0/[0.03]" />
							{/if}
						{/each}
					</div>
				{/if}
			{/if}
		</UserSettingSection>
	</div>
</div>

<ConfirmDialog
	bind:show={showDeleteConfirm}
	confirmLabel={$i18n.t('Remove')}
	on:confirm={async () => {
		if (!deleteTargetId) return;
		await deleteNotificationTarget(localStorage.token, deleteTargetId);
		await loadTargets();
	}}
/>

<Modal
	ariaLabel={editingId
		? $i18n.t('Edit')
		: $i18n.t('settings.personal.notifications.addNotificationTarget.label')}
	size="sm"
	bind:show={formOpen}
>
	<div class="p-4">
		<h2 class="mb-3 text-sm font-medium text-base-900 dark:text-base-0">
			{editingId
				? $i18n.t('Edit')
				: $i18n.t('settings.personal.notifications.addNotificationTarget.label')}
		</h2>

		<label
			for="notification-form-id"
			class="block text-[0.625rem] text-base-500 dark:text-base-400"
		>
			{$i18n.t('Target ID for notify')}
		</label>
		<input
			id="notification-form-id"
			bind:value={form.id}
			placeholder={$i18n.t('Target ID')}
			autocomplete="off"
			spellcheck="false"
			class="block w-full bg-transparent py-0.5 font-mono text-[0.8125rem] text-base-700 outline-none placeholder:text-base-300 dark:text-base-300 dark:placeholder:text-base-700"
		/>

		<label
			for="notification-form-url"
			class="block mt-2 text-[0.625rem] text-base-500 dark:text-base-400"
		>
			{$i18n.t('Webhook')}
		</label>
		<input
			id="notification-form-url"
			type="url"
			bind:value={form.url}
			placeholder={editingId
				? $i18n.t('Keep current webhook URL')
				: 'https://hooks.slack.com/services/...'}
			autocomplete="off"
			spellcheck="false"
			class="block w-full bg-transparent py-0.5 font-mono text-[0.8125rem] text-base-700 outline-none placeholder:text-base-300 dark:text-base-300 dark:placeholder:text-base-700"
		/>

		<div class="mt-3 mb-1 text-[0.625rem] text-base-500 dark:text-base-400">
			{$i18n.t('Automatic Events')}
		</div>
		<div class="flex flex-wrap gap-1">
			{#each events as event}
				<button
					class="h-6 rounded-md px-2 text-[0.6875rem] transition-colors {form.events.includes(
						event.event
					)
						? 'bg-base-200/60 text-base-900 dark:bg-base-0/10 dark:text-base-0'
						: 'text-base-500 hover:text-base-800 dark:hover:text-base-300'}"
					type="button"
					on:click={() => toggleFormEvent(event.event)}
				>
					{$i18n.t(event.label)}
				</button>
			{/each}
		</div>

		{#if form.events.length}
			<div class="mt-3 mb-1 text-[0.625rem] text-base-500 dark:text-base-400">
				{$i18n.t('Automatic Delivery')}
			</div>
			<div class="flex gap-1">
				{#each ['away', 'always'] as mode}
					<button
						class="h-6 rounded-md px-2 text-[0.6875rem] transition-colors {form.delivery === mode
							? 'bg-base-200/60 text-base-900 dark:bg-base-0/10 dark:text-base-0'
							: 'text-base-500 hover:text-base-800 dark:hover:text-base-300'}"
						type="button"
						on:click={() => (form.delivery = mode as 'away' | 'always')}
					>
						{mode === 'away' ? $i18n.t('Only when away') : $i18n.t('Always')}
					</button>
				{/each}
			</div>
		{/if}

		<p class="mt-3 text-[0.625rem] text-base-500 dark:text-base-400">
			{$i18n.t(
				'The notify tool always sends to an enabled target, regardless of automatic event settings.'
			)}
		</p>

		<div class="mt-4 flex justify-end gap-3">
			<button
				class="text-[0.8125rem] text-base-400 transition-colors duration-100 hover:text-base-600 dark:hover:text-base-300"
				type="button"
				on:click={() => (formOpen = false)}
			>
				{$i18n.t('Cancel')}
			</button>
			<button
				class="flex h-7 shrink-0 items-center justify-center gap-1.5 rounded-lg bg-base-900 px-2.5 text-xs font-normal text-base-0 transition hover:bg-base-1000 disabled:opacity-60 dark:bg-base-100 dark:text-base-900 dark:hover:bg-base-0"
				type="button"
				on:click={saveTarget}
				disabled={savingTarget || (!editingId && !form.url.trim())}
			>
				{savingTarget ? $i18n.t('Saving...') : $i18n.t('Save')}
			</button>
		</div>
	</div>
</Modal>
