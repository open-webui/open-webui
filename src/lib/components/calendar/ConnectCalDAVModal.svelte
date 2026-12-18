<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import { createEventDispatcher, getContext } from 'svelte';
	import { toast } from 'svelte-sonner';

	import Modal from '$lib/components/common/Modal.svelte';
	import XMark from '$lib/components/icons/XMark.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import Checkbox from '$lib/components/common/Checkbox.svelte';

	import {
		discoverCalDAVCalendars,
		connectCalDAVCalendars,
		type CalDAVCalendar
	} from '$lib/apis/calendar';

	const i18n = getContext('i18n');
	const dispatch = createEventDispatcher();

	export let show = false;

	let url = '';
	let username = '';
	let password = '';
	let loading = false;
	// The account's calendars once found; null while the account is being entered.
	let found: CalDAVCalendar[] | null = null;
	let chosen = new Set<string>();

	function reset() {
		url = '';
		username = '';
		password = '';
		found = null;
		chosen = new Set();
		loading = false;
	}

	$: if (show) reset();

	const submitHandler = async () => {
		if (!url.trim() || !username.trim() || !password) {
			toast.error($i18n.t('Server, username and password are required'));
			return;
		}

		loading = true;
		try {
			const account = { url: url.trim(), username: username.trim(), password };
			if (found === null) {
				found = await discoverCalDAVCalendars(getAccessToken(), account);
				chosen = new Set(found.filter((c) => !c.connected).map((c) => c.url));
				return;
			}
			const calendars = found.filter((c) => !c.connected && chosen.has(c.url));
			if (calendars.length === 0) {
				toast.error($i18n.t('Choose at least one calendar'));
				return;
			}
			const result = await connectCalDAVCalendars(getAccessToken(), { ...account, calendars });
			if (result) {
				toast.success($i18n.t('Calendar created'));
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

<Modal ariaLabel={$i18n.t('Add CalDAV account')} size="sm" bind:show>
	<div>
		<!-- Header -->
		<div class="flex justify-between items-center dark:text-base-100 px-4 pt-3 pb-1">
			<h3 class="text-sm font-medium">{$i18n.t('Add CalDAV account')}</h3>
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
			{#if found === null}
				<div>
					<label for="caldav-url" class="block mb-1 text-xs text-base-500"
						>{$i18n.t('Server')}</label
					>
					<input
						id="caldav-url"
						class="w-full text-sm bg-transparent outline-hidden placeholder:text-base-300 dark:placeholder:text-base-700"
						type="url"
						autocomplete="url"
						bind:value={url}
						placeholder="caldav.example.com"
					/>
				</div>
				<div>
					<label for="caldav-username" class="block mb-1 text-xs text-base-500"
						>{$i18n.t('Username')}</label
					>
					<input
						id="caldav-username"
						class="w-full text-sm bg-transparent outline-hidden placeholder:text-base-300 dark:placeholder:text-base-700"
						type="text"
						autocomplete="username"
						bind:value={username}
						placeholder="you@example.com"
					/>
				</div>
				<div>
					<label for="caldav-password" class="block mb-1 text-xs text-base-500"
						>{$i18n.t('Password')}</label
					>
					<input
						id="caldav-password"
						class="w-full text-sm bg-transparent outline-hidden placeholder:text-base-300 dark:placeholder:text-base-700"
						type="password"
						autocomplete="current-password"
						bind:value={password}
						placeholder={$i18n.t('Password or app password')}
						on:keydown={(e) => {
							if (e.isComposing || e.keyCode === 229) return;
							if (e.key === 'Enter') submitHandler();
						}}
					/>
					<div class="mt-1 text-xs text-base-400 dark:text-base-500">
						{$i18n.t('iCloud and Fastmail need an app password, made in your account settings.')}
					</div>
				</div>
			{:else}
				<div class="flex flex-col gap-2">
					{#each found as cal (cal.url)}
						<div class="flex items-center gap-2 text-sm">
							<Checkbox
								state={cal.connected || chosen.has(cal.url) ? 'checked' : 'unchecked'}
								disabled={cal.connected}
								ariaLabel={cal.name}
								on:change={(e) => {
									e.detail === 'checked' ? chosen.add(cal.url) : chosen.delete(cal.url);
									chosen = chosen;
								}}
							/>
							<span
								class="size-2.5 shrink-0 rounded-full"
								style="background-color: {cal.color || '#3b82f6'};"
							></span>
							<span class="min-w-0 flex-1 truncate">{cal.name}</span>
							{#if cal.connected}
								<span class="shrink-0 text-xs text-base-400">{$i18n.t('Added')}</span>
							{/if}
						</div>
					{/each}
				</div>
			{/if}
		</div>

		<!-- Bottom toolbar -->
		<div class="flex items-center px-4 pb-3.5 pt-2 gap-2">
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
				{found === null ? $i18n.t('Continue') : $i18n.t('Add')}
				{#if loading}
					<span class="shrink-0"><Spinner className="size-3" /></span>
				{/if}
			</button>
		</div>
	</div>
</Modal>
