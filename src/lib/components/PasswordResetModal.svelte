<script lang="ts">
	import { getContext, onDestroy } from 'svelte';
	import { toast } from 'svelte-sonner';

	import { requestPasswordReset, confirmPasswordReset } from '$lib/apis/auths';

	import Modal from './common/Modal.svelte';
	import Spinner from './common/Spinner.svelte';
	import SensitiveInput from './common/SensitiveInput.svelte';
	import LockClosed from './icons/LockClosed.svelte';
	import XMark from './icons/XMark.svelte';

	const i18n = getContext('i18n');

	export let show = false;
	// 로그인 폼에 적어 둔 주소를 넘겨받아 그대로 쓴다
	export let email = '';
	// 변경이 끝나면 호출 — 로그인 폼이 이메일을 채우는 데 쓴다
	export let onDone: (email: string) => void = () => {};

	let step: 'request' | 'confirm' = 'request';
	let address = '';
	let code = '';
	let newPassword = '';
	let confirmPassword = '';
	let submitting = false;

	// 아래 두 값은 서버 응답을 그대로 보여 주는 안내용이다. 만료·재발송 판정은 서버가 한다.
	let validMinutes = 10;
	let resendLeft = 0;
	let resendTimer: ReturnType<typeof setInterval> | null = null;

	const stopResendTimer = () => {
		if (resendTimer) {
			clearInterval(resendTimer);
			resendTimer = null;
		}
	};

	// 남은 초를 브라우저 시계가 아니라 지나간 틱 수로 센다 (시계가 어긋나 있어도 영향 없음)
	const startResendTimer = (seconds: number) => {
		stopResendTimer();
		resendLeft = Math.max(0, Math.floor(seconds));
		if (resendLeft === 0) return;
		resendTimer = setInterval(() => {
			resendLeft -= 1;
			if (resendLeft <= 0) {
				resendLeft = 0;
				stopResendTimer();
			}
		}, 1000);
	};

	let opened = false;
	$: if (show && !opened) {
		opened = true;
		step = 'request';
		address = email;
		code = '';
		newPassword = '';
		confirmPassword = '';
		submitting = false;
		stopResendTimer();
		resendLeft = 0;
	} else if (!show && opened) {
		opened = false;
		stopResendTimer();
	}

	onDestroy(stopResendTimer);

	const sendCode = async (resend = false) => {
		if (submitting || !address.trim()) return;
		submitting = true;
		try {
			const res = await requestPasswordReset(address.trim());
			validMinutes = Math.max(1, Math.round((res?.expires_in ?? 600) / 60));
			startResendTimer(res?.resend_after ?? 60);
			step = 'confirm';
			if (resend) {
				toast.success($i18n.t('A new verification code has been requested.'));
			}
		} catch (error) {
			toast.error(`${error}`);
		} finally {
			submitting = false;
		}
	};

	const changePassword = async () => {
		if (submitting) return;
		if (newPassword !== confirmPassword) {
			toast.error($i18n.t('Passwords do not match.'));
			return;
		}
		submitting = true;
		try {
			await confirmPasswordReset(address.trim(), code.trim(), newPassword);
			toast.success(
				$i18n.t('Your password has been changed. Please sign in with your new password.')
			);
			onDone(address.trim());
			show = false;
		} catch (error) {
			toast.error(`${error}`);
		} finally {
			submitting = false;
		}
	};

	const fieldClass =
		'flex h-[2.625rem] items-center rounded-xl border border-base-200 px-3 transition-colors focus-within:border-base-400 dark:border-base-800 dark:focus-within:border-base-600';
	const inputClass =
		'w-full bg-transparent text-[0.8125rem] leading-5 outline-hidden placeholder:text-base-300 dark:placeholder:text-base-600';
	const labelClass = 'mb-1 block text-xs text-base-500 dark:text-base-400';
	const primaryButtonClass =
		'flex h-9 w-full items-center justify-center gap-1.5 rounded-xl bg-base-900 text-[0.8125rem] font-medium text-base-0 transition hover:bg-base-1000 aria-disabled:opacity-50 dark:bg-base-100 dark:text-base-900 dark:hover:bg-base-0';
</script>

<Modal bind:show size="sm" ariaLabel={$i18n.t('Reset Password')}>
	<div class="px-5 pt-4 pb-5 text-base-900 dark:text-base-0">
		<div class="mb-3 flex items-center gap-2.5">
			<div
				class="flex size-7 shrink-0 items-center justify-center rounded-lg bg-base-100 text-base-600 dark:bg-base-850 dark:text-base-300"
			>
				<LockClosed className="size-3.5" strokeWidth="1.8" />
			</div>
			<h1 class="flex-1 text-sm font-medium">{$i18n.t('Reset Password')}</h1>
			<button
				type="button"
				class="rounded-lg p-1 text-base-400 transition hover:bg-base-100 hover:text-base-700 dark:hover:bg-base-850 dark:hover:text-base-200"
				aria-label={$i18n.t('Close')}
				on:click={() => (show = false)}
			>
				<XMark className="size-4" />
			</button>
		</div>

		{#if step === 'request'}
			<form class="flex flex-col gap-3.5" on:submit|preventDefault={() => sendCode()}>
				<p class="break-keep text-[0.8125rem] leading-[1.4rem] text-base-600 dark:text-base-400">
					{$i18n.t('Enter your account email and we will send you a verification code.')}
				</p>

				<div>
					<label for="password-reset-email" class={labelClass}>{$i18n.t('Email')}</label>
					<div class={fieldClass}>
						<input
							id="password-reset-email"
							bind:value={address}
							type="text"
							inputmode="email"
							autocomplete="email"
							class={inputClass}
							placeholder={$i18n.t('Enter Your Email')}
							required
						/>
					</div>
				</div>

				<button type="submit" class={primaryButtonClass} aria-disabled={submitting}>
					{$i18n.t('Send verification code')}
					{#if submitting}<Spinner className="size-3.5" />{/if}
				</button>
			</form>
		{:else}
			<form class="flex flex-col gap-3.5" on:submit|preventDefault={changePassword}>
				<p
					class="break-keep rounded-xl bg-base-50 px-3.5 py-2.5 text-xs leading-5 text-base-600 dark:bg-base-850 dark:text-base-400"
				>
					{$i18n.t(
						'If this address belongs to a registered account, a verification code has been sent. The code is valid for {{minutes}} minutes.',
						{ minutes: validMinutes }
					)}
					<span class="mt-0.5 block font-medium text-base-900 dark:text-base-100">{address}</span>
				</p>

				<div>
					<label for="password-reset-code" class={labelClass}>{$i18n.t('Verification code')}</label>
					<div class={fieldClass}>
						<input
							id="password-reset-code"
							bind:value={code}
							type="text"
							inputmode="numeric"
							autocomplete="one-time-code"
							maxlength="6"
							class="{inputClass} tracking-[0.3em] placeholder:tracking-normal"
							placeholder={$i18n.t('6-digit code from the email')}
							required
						/>
					</div>
				</div>

				<div>
					<label for="password-reset-new" class={labelClass}>{$i18n.t('New Password')}</label>
					<div class={fieldClass}>
						<SensitiveInput
							id="password-reset-new"
							bind:value={newPassword}
							type="password"
							class={inputClass}
							placeholder={$i18n.t('Enter a new password')}
							autocomplete="new-password"
							screenReader={false}
							required
						/>
					</div>
				</div>

				<div>
					<label for="password-reset-confirm" class={labelClass}
						>{$i18n.t('Confirm Password')}</label
					>
					<div class={fieldClass}>
						<SensitiveInput
							id="password-reset-confirm"
							bind:value={confirmPassword}
							type="password"
							class={inputClass}
							placeholder={$i18n.t('Enter the new password again')}
							autocomplete="new-password"
							screenReader={false}
							required
						/>
					</div>
				</div>

				<button type="submit" class={primaryButtonClass} aria-disabled={submitting}>
					{$i18n.t('Change Password')}
					{#if submitting}<Spinner className="size-3.5" />{/if}
				</button>

				<div class="flex items-center justify-between text-xs text-base-500 dark:text-base-400">
					<button
						type="button"
						class="underline underline-offset-2 transition hover:text-base-900 disabled:no-underline disabled:opacity-60 dark:hover:text-base-100"
						disabled={resendLeft > 0 || submitting}
						on:click={() => sendCode(true)}
					>
						{resendLeft > 0
							? $i18n.t('Resend code ({{seconds}}s)', { seconds: resendLeft })
							: $i18n.t('Resend code')}
					</button>
					<button
						type="button"
						class="underline underline-offset-2 transition hover:text-base-900 dark:hover:text-base-100"
						on:click={() => {
							step = 'request';
							code = '';
						}}
					>
						{$i18n.t('Use a different email')}
					</button>
				</div>
			</form>
		{/if}
	</div>
</Modal>
