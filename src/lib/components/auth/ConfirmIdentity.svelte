<script lang="ts">
	import { getContext, onDestroy, onMount } from 'svelte';
	import { WEBUI_API_BASE_URL, WEBUI_BASE_URL } from '$lib/constants';
	import { confirmation } from '$lib/apis/auths/reauth';
	import { user } from '$lib/stores';
	import Modal from '$lib/components/common/Modal.svelte';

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
	const inputClass =
		'mt-1 w-full rounded-lg border border-base-200 bg-transparent px-3 py-2 dark:border-base-700';

	function finish(confirmed = false) {
		if (prompt === $confirmation) prompt?.finish(confirmed && account === $user?.id);
	}

	onMount(async () => {
		try {
			const response = await fetch(endpoint + '/options', {
				method: 'POST',
				credentials: 'same-origin'
			});
			const data = await response.json();
			if (!response.ok) throw new Error(data.detail);
			options = data;
			if (!data.password && !data.factor && !data.providers.length)
				error = $i18n.t('No verification method available. Sign in again.');
		} catch (cause) {
			error = cause instanceof Error ? cause.message : String(cause);
		}
	});

	onDestroy(() => {
		clearTimeout(timer);
		popup?.close();
		finish();
	});

	async function verify() {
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
				busy = false;
				return;
			}
			timer = setTimeout(check, 1500);
		};
		timer = setTimeout(check, 1000);
	}
</script>

<Modal size="sm" onRequestClose={() => finish()} ariaLabel={$i18n.t('Confirm your identity')}>
	<form
		class="space-y-4 p-4 text-sm text-base-900 dark:text-base-100"
		on:submit|preventDefault={verify}
	>
		<div>
			<h2 class="text-base font-medium">{$i18n.t('Confirm your identity')}</h2>
			<p class="mt-1 text-base-500">
				{prompt?.action === 'device'
					? $i18n.t('Verify your identity to sign in on a new device.')
					: $i18n.t('Verify your identity to create an API key.')}
			</p>
		</div>
		{#if options?.ldap}
			<label class="block"
				>{$i18n.t('Username')}<input
					class={inputClass}
					autocomplete="username"
					bind:value={username}
					required
				/></label
			>
		{/if}
		{#if options?.password}
			<label class="block"
				>{$i18n.t('Password')}<input
					type="password"
					class={inputClass}
					autocomplete="current-password"
					bind:value={password}
					required
				/></label
			>
		{/if}
		{#if options?.factor}
			<label class="block"
				>{$i18n.t('Authenticator code')}<input
					class={inputClass}
					inputmode="numeric"
					autocomplete="one-time-code"
					maxlength="6"
					pattern="[0-9]{6}"
					bind:value={code}
					required
				/></label
			>
		{/if}
		{#each options?.providers ?? [] as provider}
			<button
				type="button"
				class="w-full rounded-xl border border-base-200 py-2 dark:border-base-700"
				disabled={busy}
				on:click={() => verifyProvider(provider)}
				>{$i18n.t('Continue with {{provider}}', { provider })}</button
			>
		{/each}
		{#if error}<p role="alert" class="text-red-500">{error}</p>{/if}
		<div class="flex justify-end gap-2">
			<button type="button" class="px-4 py-2" on:click={() => finish()}>{$i18n.t('Cancel')}</button>
			{#if prompt?.action === 'device' && options && !options.password && !options.factor && !options.providers.length}
				<!-- The authorization page saved the pending PKCE request in this tab. -->
				<a
					class="rounded-xl bg-base-900 px-4 py-2 text-base-0 dark:bg-base-100 dark:text-base-900"
					href="/auth?state=logout&form=signin"
					data-sveltekit-reload>{$i18n.t('Sign in again')}</a
				>
			{:else if options?.password || options?.factor}
				<button
					type="submit"
					disabled={busy}
					class="rounded-xl bg-base-900 px-4 py-2 text-base-0 disabled:opacity-50 dark:bg-base-100 dark:text-base-900"
					>{$i18n.t('Confirm')}</button
				>
			{/if}
		</div>
	</form>
</Modal>
