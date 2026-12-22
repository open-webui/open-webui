<script lang="ts">
	import { getAccessToken, clearAccessToken } from '$lib/stores/session';
	import UserSettingRow from '../UserSettingRow.svelte';
	import UserSettingSection from '../UserSettingSection.svelte';
	import { onMount, getContext } from 'svelte';
	import { mfaRequest } from '$lib/apis/auths/mfa';
	import type { MfaManagementFlow } from '$lib/components/auth/MfaManagement.svelte';
	const i18n: any = getContext('i18n');
	const showMfaManagement = getContext<(flow: MfaManagementFlow) => void>('showMfaManagement');
	let status: { enabled: boolean; required: boolean; recovery_codes_remaining: number } | null =
		null;
	let code = '';
	let recovery = false;
	let busy = false;
	let error = '';
	let reauthenticate = false;
	let show = false;
	const actionButtonClass =
		'text-xs text-base-500 transition-colors hover:text-base-700 disabled:opacity-40 dark:text-base-500 dark:hover:text-base-200';
	onMount(async () => {
		try {
			status = await mfaRequest('status', undefined, getAccessToken());
		} catch (e) {
			error = e instanceof Error ? e.message : String(e);
		}
	});
	const signIn = () => {
		clearAccessToken();
		window.location.href = '/auth?state=logout&form=signin';
	};
	const manage = async (replace: boolean) => {
		if (busy) return;
		if (!replace) {
			showMfaManagement({ code, recovery, token: getAccessToken() });
			code = '';
			return;
		}
		busy = true;
		error = '';
		try {
			const response = await mfaRequest('replace', { code, recovery }, getAccessToken());
			code = '';
			showMfaManagement({ challenge: response });
		} catch (e) {
			reauthenticate = e instanceof Error && e.message === 'reauthentication_required';
			error = reauthenticate
				? $i18n.t('Sign in again before changing your authenticator settings.')
				: e instanceof Error
					? e.message
					: String(e);
		} finally {
			busy = false;
		}
	};
</script>

<div class="sr-only" aria-live="polite" aria-atomic="true">{error}</div>

{#if status?.required || error}
	<UserSettingSection title={$i18n.t('Multi-factor authentication')}>
		<div class="space-y-2.5 text-xs">
			{#if status}
				<UserSettingRow let:labelId>
					<span slot="label"
						>{status.enabled
							? $i18n.t('Authenticator configured')
							: $i18n.t('Authenticator not configured')}</span
					>
					{#if status.required && status.enabled}<button
							id={`${labelId}-control`}
							type="button"
							class={actionButtonClass}
							aria-expanded={show}
							on:click={() => {
								show = !show;
							}}>{show ? $i18n.t('Hide') : $i18n.t('Manage')}</button
						>{/if}
				</UserSettingRow>
				<p class="text-[0.6875rem] text-base-500 dark:text-base-400">
					{status.enabled
						? $i18n.t('{{COUNT}} recovery codes remaining', {
								COUNT: status.recovery_codes_remaining
							})
						: $i18n.t('Managed by your administrator.')}
				</p>
				{#if show && status.required && status.enabled}
					<div class="w-full sm:max-w-md space-y-2.5 py-1">
						<p class="text-[0.6875rem] leading-4 text-base-500 dark:text-base-400">
							{$i18n.t('Verify with a fresh code. Changes sign out all devices.')}
						</p>
						<label class="block text-base-800 dark:text-base-200"
							>{recovery ? $i18n.t('Recovery code') : $i18n.t('Authenticator code')}<input
								class="mt-1 h-7 w-full rounded-lg border border-base-100/50 bg-base-50/40 px-2 text-xs text-base-700 outline-hidden transition-colors focus:border-blue-400 dark:border-base-0/[0.04] dark:bg-base-0/[0.03] dark:text-base-300 dark:focus:border-blue-500"
								autocomplete="one-time-code"
								bind:value={code}
								maxlength={recovery ? 128 : 6}
								inputmode={recovery ? 'text' : 'numeric'}
							/></label
						>
						<label class="flex items-center gap-2 text-[0.6875rem] text-base-500"
							><input
								class="size-3 rounded-sm"
								type="checkbox"
								bind:checked={recovery}
								on:change={() => {
									code = '';
								}}
							/>{$i18n.t('Use a recovery code')}</label
						>
						<div class="flex flex-wrap gap-4">
							<button
								type="button"
								class={actionButtonClass}
								disabled={busy || !code}
								on:click={() => manage(true)}>{$i18n.t('Replace authenticator')}</button
							><button
								type="button"
								class={actionButtonClass}
								disabled={busy || !code}
								on:click={() => manage(false)}>{$i18n.t('Generate recovery codes')}</button
							>
						</div>
					</div>
				{/if}
			{/if}
			{#if error}<p class="text-[0.6875rem] text-red-500">{error}</p>{/if}
			{#if reauthenticate}<button type="button" class={actionButtonClass} on:click={signIn}
					>{$i18n.t('Sign in again')}</button
				>{/if}
		</div>
	</UserSettingSection>
{/if}
