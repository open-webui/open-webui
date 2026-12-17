<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import { getContext, createEventDispatcher, onMount, tick } from 'svelte';
	const i18n = getContext('i18n');

	import { toast } from 'svelte-sonner';
	import { page } from '$app/stores';
	import { goto } from '$app/navigation';

	import { updateUserStatus } from '$lib/apis/users';
	import { mobile, settings, user } from '$lib/stores';

	import Spinner from '$lib/components/common/Spinner.svelte';
	import Modal from '$lib/components/common/Modal.svelte';
	import XMark from './icons/XMark.svelte';
	import EmojiPicker from '$lib/components/common/EmojiPicker.svelte';
	import FaceSmile from './icons/EmojiFace.svelte';
	import Emoji from '$lib/components/common/Emoji.svelte';

	export let show = false;
	export let onSave: Function = () => {};

	let emoji = '';
	let message = '';

	let loading = false;

	const highContrastInputClass =
		'rounded-lg border border-base-100/50 bg-base-50/40 px-2 py-1.5 text-base-700 outline-hidden transition-colors placeholder:text-base-300 focus:border-blue-400 dark:border-base-0/[0.04] dark:bg-base-0/[0.03] dark:text-base-300 dark:placeholder:text-base-700 dark:focus:border-blue-500';

	const submitHandler = async () => {
		loading = true;
		const res = await updateUserStatus(getAccessToken(), {
			status_emoji: emoji,
			status_message: message
		}).catch((error) => {
			toast.error(`${error}`);
			loading = false;
			return null;
		});

		if (res) {
			toast.success($i18n.t('Status updated successfully'));
			onSave();
			show = false;
		}

		loading = false;
	};

	$: if (show) {
		init();
	} else {
		resetHandler();
	}

	const init = async () => {
		emoji = $user?.status_emoji || '';
		message = $user?.status_message || '';
		if ($mobile) return;

		await tick();
		const input = document.getElementById('status-message') as HTMLInputElement;
		if (input) {
			input.focus();
			input.select();
		}
	};

	const resetHandler = () => {
		emoji = '';
		message = '';
		loading = false;
	};
</script>

<Modal ariaLabel={$i18n.t('Set your status')} size="sm" bind:show>
	<div>
		<div class=" flex justify-between dark:text-base-300 px-4 pt-3 pb-1">
			<div class=" text-sm self-center">
				{$i18n.t('Set your status')}
			</div>
			<button
				aria-label={$i18n.t('Close')}
				class="self-center rounded-lg py-1 text-base-500 transition hover:text-base-700 dark:text-base-400 dark:hover:text-base-200 px-0"
				on:click={() => {
					show = false;
				}}
			>
				<XMark className={'size-4'} />
			</button>
		</div>

		<div class="flex flex-col md:flex-row w-full px-4 pb-4 md:space-x-4 dark:text-base-200">
			<div class=" flex flex-col w-full sm:flex-row sm:justify-center sm:space-x-6">
				<form
					class="flex flex-col w-full"
					on:submit|preventDefault={() => {
						submitHandler();
					}}
				>
					<div>
						<div class="text-xs text-base-500 mb-1.5">
							{$i18n.t('Status')}
						</div>

						<div
							class="flex items-center px-2.5 py-2 gap-3 border border-base-100/50 dark:border-base-850/50 rounded-xl"
						>
							<EmojiPicker
								onClose={() => {}}
								onSubmit={(name) => {
									console.log(name);
									emoji = name;
								}}
							>
								<button type="button" aria-label={$i18n.t('Emoji')} class=" flex items-center">
									{#if emoji}
										<Emoji shortCode={emoji} />
									{:else}
										<FaceSmile />
									{/if}
								</button>
							</EmojiPicker>

							<input
								aria-label={$i18n.t('Status')}
								id="status-message"
								type="text"
								bind:value={message}
								class={`w-full flex-1 text-sm ${($settings?.highContrastMode ?? false) ? highContrastInputClass : 'bg-transparent outline-hidden placeholder:text-base-300 dark:placeholder:text-base-700'}`}
								placeholder={$i18n.t("What's on your mind?")}
								autocomplete="off"
								required
							/>

							<button
								type="button"
								aria-label={$i18n.t('Clear')}
								on:click={() => {
									emoji = '';
									message = '';
								}}
							>
								<XMark />
							</button>
						</div>
					</div>

					<div class="flex justify-end pt-3 text-sm font-normal gap-1.5">
						<button
							class="flex h-7 shrink-0 items-center justify-center gap-1.5 rounded-lg bg-base-900 px-2.5 text-xs font-normal text-base-0 transition hover:bg-base-1000 disabled:opacity-60 dark:bg-base-100 dark:text-base-900 dark:hover:bg-base-0 disabled:cursor-not-allowed"
							type="submit"
							disabled={loading}
						>
							{$i18n.t('Save')}

							{#if loading}
								<div class="shrink-0">
									<Spinner className="size-3" />
								</div>
							{/if}
						</button>
					</div>
				</form>
			</div>
		</div>
	</div>
</Modal>
