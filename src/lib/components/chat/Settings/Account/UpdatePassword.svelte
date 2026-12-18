<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import UserSettingRow from '../UserSettingRow.svelte';
	import { getContext } from 'svelte';
	import { toast } from 'svelte-sonner';
	import { getLogoutRedirectUrl, updateUserPassword, userSignOut } from '$lib/apis/auths';
	import SensitiveInput from '$lib/components/common/SensitiveInput.svelte';

	const i18n = getContext('i18n');

	let show = false;
	let currentPassword = '';
	let newPassword = '';
	let newPasswordConfirm = '';
	const actionButtonClass =
		'text-xs text-base-500 transition-colors hover:text-base-900 dark:text-base-500 dark:hover:text-base-0';

	const updatePasswordHandler = async () => {
		if (newPassword === newPasswordConfirm) {
			const res = await updateUserPassword(getAccessToken(), currentPassword, newPassword).catch(
				(error) => {
					toast.error(`${error}`);
					return null;
				}
			);

			if (res) {
				// This session is no longer trusted once the password it was issued under changes
				toast.success($i18n.t('Password updated. Please sign in again.'));

				const signOutRes = await userSignOut().catch((error) => {
					console.error(error);
					return null;
				});

				location.href = getLogoutRedirectUrl(signOutRes?.redirect_url);
			}

			currentPassword = '';
			newPassword = '';
			newPasswordConfirm = '';
		} else {
			toast.error(
				$i18n.t("The passwords you entered don't quite match. Please double-check and try again.")
			);
			newPassword = '';
			newPasswordConfirm = '';
		}
	};
</script>

<form
	class="flex flex-col text-sm"
	on:submit|preventDefault={() => {
		updatePasswordHandler();
	}}
>
	<UserSettingRow let:labelId>
		<span slot="label">
			{$i18n.t('settings.personal.account.changePassword.label')}
		</span>
		<button
			id={`${labelId}-control`}
			class={actionButtonClass}
			type="button"
			aria-expanded={show}
			on:click={() => {
				show = !show;
			}}>{show ? $i18n.t('Hide') : $i18n.t('Show')}</button
		>
	</UserSettingRow>
	<p class="mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
		{$i18n.t('settings.personal.account.changePassword.description')}
	</p>

	{#if show}
		<div class="py-2.5 space-y-2.5">
			<div class="flex flex-col w-full">
				<div class="mb-1 text-xs text-base-800 dark:text-base-200">
					{$i18n.t('settings.personal.account.currentPassword.label')}
				</div>

				<div class="flex-1">
					<SensitiveInput
						variant="settings"
						type="password"
						bind:value={currentPassword}
						placeholder={$i18n.t('Enter your current password')}
						autocomplete="current-password"
						required
					/>
				</div>
			</div>

			<div class="flex flex-col w-full">
				<div class="mb-1 text-xs text-base-800 dark:text-base-200">
					{$i18n.t('settings.personal.account.newPassword.label')}
				</div>

				<div class="flex-1">
					<SensitiveInput
						variant="settings"
						type="password"
						bind:value={newPassword}
						placeholder={$i18n.t('Enter your new password')}
						autocomplete="new-password"
						required
					/>
				</div>
			</div>

			<div class="flex flex-col w-full">
				<div class="mb-1 text-xs text-base-800 dark:text-base-200">
					{$i18n.t('settings.personal.account.confirmPassword.label')}
				</div>

				<div class="flex-1">
					<SensitiveInput
						variant="settings"
						type="password"
						bind:value={newPasswordConfirm}
						placeholder={$i18n.t('Confirm your new password')}
						autocomplete="new-password"
						required
					/>
				</div>
			</div>
		</div>

		<div class="flex justify-end">
			<button class={actionButtonClass}>
				{$i18n.t('settings.personal.account.updatePassword.label')}
			</button>
		</div>
	{/if}
</form>
