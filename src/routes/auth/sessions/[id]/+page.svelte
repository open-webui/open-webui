<script lang="ts">
	import ConfirmIdentity from '$lib/components/auth/ConfirmIdentity.svelte';
	import { beginDeviceLogin, confirmation, confirmedPost } from '$lib/apis/auths/reauth';
	import { getContext, onMount } from 'svelte';
	import { get, type Readable } from 'svelte/store';
	import type { i18n as I18n } from 'i18next';
	import { page } from '$app/stores';
	import { goto } from '$app/navigation';
	import { user, config, WEBUI_NAME } from '$lib/stores';
	import { WEBUI_BASE_URL } from '$lib/constants';
	import Spinner from '$lib/components/common/Spinner.svelte';

	const i18n = getContext<Readable<I18n>>('i18n');

	let error = '';

	onMount(async () => {
		if (!/^[a-f0-9-]{36}$/i.test($page.params.id ?? '')) {
			error = $i18n.t('Invalid login request.');
			return;
		}
		const continuation = `/auth/sessions/${$page.params.id}`;
		sessionStorage.setItem('auth:continue', continuation);
		try {
			if (!get(user)) {
				await beginDeviceLogin($page.params.id!);
				const provider = $page.url.searchParams.get('provider');
				if (provider && Object.hasOwn(get(config)?.oauth?.providers ?? {}, provider)) {
					location.href = `${WEBUI_BASE_URL}/oauth/${encodeURIComponent(provider)}/login`;
				} else {
					await goto('/auth?redirect=' + encodeURIComponent(continuation));
				}
				return;
			}
			const response = await confirmedPost(
				`/auths/sessions/${encodeURIComponent($page.params.id ?? '')}/authorize`,
				'device'
			);
			const result = await response.json();
			if (!response.ok) throw new Error(result.detail || $i18n.t('Could not complete sign-in.'));
			const callback = new URL(result.redirect_uri);
			if (callback.protocol !== 'http:' || callback.hostname !== '127.0.0.1')
				throw new Error($i18n.t('Invalid callback.'));
			sessionStorage.removeItem('auth:continue');
			location.assign(callback.href);
		} catch (cause) {
			sessionStorage.removeItem('auth:continue');
			error =
				cause instanceof DOMException && cause.name === 'AbortError'
					? $i18n.t('Sign-in cancelled.')
					: cause instanceof Error
						? cause.message
						: String(cause);
		}
	});
</script>

<svelte:head>
	<title
		>{$confirmation
			? $i18n.t('Confirm sign-in')
			: error
				? $i18n.t('Could not complete sign-in')
				: $i18n.t('Completing sign-in…')} · {$WEBUI_NAME}</title
	>
</svelte:head>

<div
	class="h-dvh overflow-y-auto bg-base-0 text-base-900 dark:bg-base-1000 dark:text-base-100 relative"
>
	<div class="w-full absolute top-0 start-0 end-0 h-8 drag-region"></div>
	<main
		id="main-content"
		tabindex="-1"
		class:pt-14={$config?.metadata?.auth_logo_position !== 'center'}
		class="min-h-dvh w-full px-4 pb-4 flex flex-col items-center justify-center text-center"
	>
		<div class="my-auto w-full max-w-xs shrink-0">
			<div class="sr-only" aria-live="polite" aria-atomic="true">{error}</div>

			{#if $config?.metadata?.auth_logo_position === 'center'}
				<div class="flex justify-center mb-6">
					<img
						crossorigin="anonymous"
						src="{WEBUI_BASE_URL}/static/favicon.png"
						class="size-24 rounded-full"
						alt="{$WEBUI_NAME} logo"
					/>
				</div>
			{/if}

			{#if $confirmation?.action === 'device'}
				<ConfirmIdentity />
			{:else if error}
				<h1 class="text-base font-medium tracking-tight">
					{$i18n.t('Could not complete sign-in')}
				</h1>
				<p class="mt-4 text-xs leading-4 text-red-600 dark:text-red-400">{error}</p>
				<p class="mt-2 text-xs leading-5 text-base-500 dark:text-base-400">
					{$i18n.t('Return to the app and sign in again.')}
				</p>
			{:else}
				<div role="status">
					<h1 class="text-base font-medium tracking-tight">{$i18n.t('Completing sign-in…')}</h1>
					<div class="mt-5 flex justify-center text-base-500 dark:text-base-400">
						<Spinner className="size-5" />
					</div>
				</div>
			{/if}
		</div>
	</main>

	{#if !$config?.metadata?.auth_logo_position || $config?.metadata?.auth_logo_position === 'top-right'}
		<div
			class="absolute top-0 m-4 sm:m-10 z-50"
			class:start-0={!$config?.metadata?.auth_logo_position}
			class:end-0={$config?.metadata?.auth_logo_position === 'top-right'}
		>
			<img
				crossorigin="anonymous"
				src="{WEBUI_BASE_URL}/static/favicon.png"
				class="w-6 rounded-full"
				alt="{$WEBUI_NAME} logo"
			/>
		</div>
	{/if}
</div>
