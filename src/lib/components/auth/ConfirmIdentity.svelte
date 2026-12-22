<script lang="ts">
	import { getContext, onDestroy, onMount, tick } from 'svelte';
	import { WEBUI_API_BASE_URL, WEBUI_BASE_URL } from '$lib/constants';
	import { page } from '$app/stores';
	import { beginDeviceLogin, confirmation } from '$lib/apis/auths/reauth';
	import { user, config } from '$lib/stores';
	import SensitiveInput from '$lib/components/common/SensitiveInput.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import {
		labelClass,
		inputClass,
		primaryButtonClass,
		secondaryButtonClass,
		linkClass
	} from './styles';

	const i18n = getContext<typeof import('$lib/i18n').default>('i18n');
	const prompt = $confirmation;
	const account = $user?.id;
	const endpoint = `${WEBUI_API_BASE_URL}/auths/reauth`;
	let options: { password: boolean; factor: boolean; ldap: boolean; providers: string[] } | null =
		null;
	let username = '';
	let password = '';
	let code = '';
	let busy = false;
	let error = '';
	let popup: Window | null = null;
	let timer: ReturnType<typeof setTimeout>;
	const device = prompt?.action === 'device';
	let form: HTMLFormElement;
	$: noVerifier = options && !options.password && !options.factor && !options.providers.length;
	$: showSignIn =
		options && ((!options.password && !options.factor) || (error && options.providers.length));

	async function signInAgain() {
		if (busy) return;
		busy = true;
		try {
			if (device) await beginDeviceLogin($page.params.id!);
			// A full sign-in can switch accounts. Return to the page without
			// replaying the original key or settings request.
			sessionStorage.setItem('auth:continue', location.pathname);
			location.assign('/auth?state=logout&form=signin');
		} catch (cause) {
			error = cause instanceof Error ? cause.message : String(cause);
			busy = false;
		}
	}

	async function focusInput() {
		await tick();
		form?.querySelector<HTMLInputElement>('input:not([readonly])')?.focus();
	}

	function finish(confirmed = false) {
		if (prompt === $confirmation) prompt?.finish(confirmed && account === $user?.id);
	}

	async function loadOptions() {
		if (prompt?.deviceName) return;
		try {
			const response = await fetch(endpoint + '/options', {
				method: 'POST',
				credentials: 'same-origin'
			});
			const data = await response.json();
			if (!response.ok) throw new Error(data.detail);
			options = data;
			await focusInput();
		} catch (cause) {
			error = cause instanceof Error ? cause.message : String(cause);
		}
	}

	onMount(loadOptions);

	onDestroy(() => {
		clearTimeout(timer);
		popup?.close();
		finish();
	});

	async function verify() {
		if (prompt?.deviceName) return finish(true);
		if (busy) return;
		busy = true;
		error = '';
		try {
			const response = await fetch(endpoint, {
				method: 'POST',
				credentials: 'same-origin',
				headers: { 'Content-Type': 'application/json' },
				body: JSON.stringify({ username, password, authenticator_token: code })
			});
			if (!response.ok) throw new Error((await response.json()).detail);
			finish(true);
		} catch (cause) {
			error = cause instanceof Error ? cause.message : String(cause);
		} finally {
			password = code = '';
			await focusInput();
			busy = false;
		}
	}

	function verifyProvider(provider: string) {
		popup = window.open(
			`${WEBUI_BASE_URL}/oauth/${encodeURIComponent(provider)}/reauth`,
			'_blank',
			'popup,width=520,height=720'
		);
		if (!popup) {
			error = $i18n.t('Allow pop-ups to confirm your identity.');
			return;
		}
		busy = true;
		error = '';
		const deadline = Date.now() + 300000;
		const check = async () => {
			const response = await fetch(endpoint, {
				credentials: 'same-origin',
				cache: 'no-store'
			}).catch(() => null);
			if (prompt !== $confirmation) return;
			if (response?.ok) return finish(true);
			if (popup?.closed || Date.now() > deadline) {
				popup?.close();
				error = $i18n.t('Could not confirm your identity. Please try again.');
				// The server allows one SSO try per options request.
				await loadOptions();
				busy = false;
				return;
			}
			timer = setTimeout(check, 1500);
		};
		timer = setTimeout(check, 1000);
	}
</script>

<form
	bind:this={form}
	class="flex flex-col text-start text-base-900 dark:text-base-100"
	on:submit|preventDefault={verify}
>
	<div class="sr-only" aria-live="polite" aria-atomic="true">{error}</div>

	{#if device}
		<h1 class="text-base font-medium tracking-tight">{$i18n.t('Sign in on a new device')}</h1>
	{:else}
		<h2 class="text-sm font-medium dark:text-base-0">{$i18n.t('Confirm your identity')}</h2>
	{/if}
	{#if prompt?.deviceName}
		<p class="mt-2 break-words text-sm text-base-600 dark:text-base-300">
			{$i18n.t('Allow {{device}} to sign in as {{email}}?', {
				device: prompt.deviceName,
				email: $user?.email
			})}
		</p>
	{:else if noVerifier}
		<p class="mt-2 text-xs leading-4 text-base-500 dark:text-base-400">
			{device
				? $i18n.t('Sign in again to approve this device.')
				: $i18n.t(
						'Your provider didn’t confirm your sign-in time. Try a password or another provider.'
					)}
		</p>
	{:else if !options && !error}
		<div role="status" class="mt-3 flex justify-center"><Spinner className="size-4" /></div>
	{:else if options}
		{#if device || options.password || options.factor}
			<div class="mt-3 flex flex-col gap-2">
				{#if options.ldap}
					<div>
						<label for="reauth-username" class={labelClass}>{$i18n.t('Username')}</label>
						<input
							id="reauth-username"
							class={inputClass}
							autocomplete="username"
							bind:value={username}
							placeholder={$i18n.t('Enter Your Username')}
							required
						/>
					</div>
				{:else if device}
					<div>
						<label for="reauth-email" class={labelClass}>{$i18n.t('Email')}</label>
						<input
							id="reauth-email"
							class={inputClass}
							autocomplete="username"
							value={$user?.email ?? ''}
							readonly
						/>
					</div>
				{/if}
				{#if options.password}
					<div>
						<label
							for="reauth-password"
							class={device || options.factor || options.ldap ? labelClass : 'sr-only'}
							>{$i18n.t('Password')}</label
						>
						<SensitiveInput
							variant="settings"
							bind:value={password}
							type="password"
							id="reauth-password"
							placeholder={device
								? $i18n.t('Enter Your Password')
								: $i18n.t('Enter your current password')}
							autocomplete="current-password"
							name="password"
							screenReader={false}
							required
						/>
					</div>
				{/if}
				{#if options.factor}
					<div>
						<label for="reauth-code" class={labelClass}>{$i18n.t('Authenticator code')}</label>
						<input
							id="reauth-code"
							class={inputClass}
							inputmode="numeric"
							autocomplete="one-time-code"
							placeholder={$i18n.t('Enter your authenticator code')}
							maxlength="6"
							pattern={'[0-9]{6}'}
							bind:value={code}
							required
						/>
					</div>
				{/if}
			</div>
		{/if}
	{/if}
	{#if error}
		<p class="mt-2 text-xs leading-4 text-red-600 dark:text-red-400">{error}</p>
	{/if}
	{#if options?.providers.length}
		<div class="mt-3 flex flex-col gap-1.5">
			{#each options.providers as provider}
				<button
					type="button"
					class={secondaryButtonClass}
					disabled={busy}
					on:click={() => verifyProvider(provider)}
				>
					{$i18n.t('Continue with {{provider}}', {
						provider: $config?.oauth?.providers?.[provider] || provider
					})}
				</button>
			{/each}
		</div>
	{/if}
	{#if device}
		{#if prompt?.deviceName || options?.password || options?.factor}
			<button class="mt-3 {primaryButtonClass}" type="submit" disabled={busy} aria-disabled={busy}>
				{$i18n.t('Sign in')}
				{#if busy}<Spinner className="size-3" />{/if}
			</button>
		{/if}
		{#if showSignIn}
			<button
				type="button"
				disabled={busy}
				on:click={signInAgain}
				class="mt-3 {noVerifier ? primaryButtonClass : secondaryButtonClass}"
				>{$i18n.t('Sign in again')}</button
			>
		{/if}
		<button
			type="button"
			class="mt-2 self-center text-[0.6875rem] font-medium {linkClass}"
			on:click={() => finish()}
		>
			{$i18n.t('Cancel')}
		</button>
	{:else}
		<div class="mt-3 flex items-center justify-end gap-3">
			<button
				type="button"
				class="text-xs text-base-500 transition-colors hover:text-base-900 dark:hover:text-base-0"
				on:click={() => finish()}
			>
				{$i18n.t('Cancel')}
			</button>
			{#if showSignIn}
				<button
					type="button"
					disabled={busy}
					on:click={signInAgain}
					class="text-xs font-medium {linkClass}">{$i18n.t('Sign in again')}</button
				>
			{/if}
			{#if options?.password || options?.factor}
				<button
					type="submit"
					class="flex h-7 shrink-0 items-center justify-center gap-1.5 rounded-lg bg-base-900 px-2.5 text-xs font-normal text-base-0 transition hover:bg-base-1000 disabled:opacity-60 dark:bg-base-100 dark:text-base-900 dark:hover:bg-base-0"
					disabled={busy}
				>
					{prompt?.action === 'settings' ? $i18n.t('Save') : $i18n.t('Create new key')}
					{#if busy}<Spinner className="size-3" />{/if}
				</button>
			{/if}
		</div>
	{/if}
</form>
