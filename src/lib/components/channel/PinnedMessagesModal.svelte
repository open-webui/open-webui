<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import { toast } from 'svelte-sonner';
	import { getContext } from 'svelte';
	const i18n = getContext('i18n');

	import { getChannelPinnedMessages, pinMessage } from '$lib/apis/channels';

	import Spinner from '$lib/components/common/Spinner.svelte';
	import Modal from '$lib/components/common/Modal.svelte';

	import XMark from '$lib/components/icons/XMark.svelte';
	import Message from './Messages/Message.svelte';
	import Loader from '../common/Loader.svelte';

	export let show = false;
	export let channel = null;
	export let onPin = (messageId, pinned) => {};

	let page = 1;
	let pinnedMessages = null;

	let allItemsLoaded = false;
	let loading = false;

	const getPinnedMessages = async () => {
		if (!channel) return;
		if (allItemsLoaded) return;

		loading = true;
		try {
			const res = await getChannelPinnedMessages(getAccessToken(), channel.id, page).catch(
				(error) => {
					toast.error(`${error}`);
					return null;
				}
			);

			if (res) {
				pinnedMessages = [...(pinnedMessages ?? []), ...res];

				if (res.length === 0) {
					allItemsLoaded = true;
				}
			}
		} catch (error) {
			console.error('Error fetching pinned messages:', error);
		} finally {
			loading = false;
		}
	};

	const init = () => {
		page = 1;
		pinnedMessages = null;
		allItemsLoaded = false;

		getPinnedMessages();
	};

	$: if (show) {
		init();
	}
</script>

{#if channel}
	<Modal ariaLabel={$i18n.t('Pinned Messages')} size="sm" bind:show>
		<div>
			<div class=" flex justify-between dark:text-base-100 px-4 pt-3 mb-1">
				<div class="text-sm font-medium self-center">
					<div class="flex items-center gap-0.5 shrink-0">
						{$i18n.t('Pinned Messages')}
					</div>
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
					<div class="flex flex-col w-full h-full pb-2 gap-1">
						{#if pinnedMessages === null}
							<div class="my-10">
								<Spinner className="size-5" />
							</div>
						{:else}
							<div
								class="max-h-[60vh] overflow-y-auto will-change-transform scrollbar-thin scrollbar-thumb-base-300 dark:scrollbar-thumb-base-700 scrollbar-track-transparent pb-2"
							>
								<div class="flex flex-col gap-2 pt-7">
									{#if pinnedMessages.length === 0}
										<div class=" text-center text-xs text-base-500 dark:text-base-400 py-6">
											{$i18n.t('No pinned messages')}
										</div>
									{:else}
										{#each pinnedMessages as message, messageIdx (message.id)}
											<Message
												id="pinned"
												className="rounded-xl px-2"
												{message}
												{channel}
												onPin={async (message) => {
													pinnedMessages = pinnedMessages.filter((m) => m.id !== message.id);
													onPin(message.id, !message.is_pinned);

													const updatedMessage = await pinMessage(
														getAccessToken(),
														message.channel_id,
														message.id,
														!message.is_pinned
													).catch((error) => {
														toast.error(`${error}`);
														return null;
													});

													init();
												}}
												onReaction={false}
												onThread={false}
												onReply={false}
												onEdit={false}
												onDelete={false}
											/>

											{#if messageIdx === pinnedMessages.length - 1 && !allItemsLoaded}
												<Loader
													on:visible={(e) => {
														console.log('visible');
														if (!loading) {
															page += 1;
															getPinnedMessages();
														}
													}}
												>
													<div
														class="w-full flex justify-center py-1 text-xs animate-pulse items-center gap-2"
													>
														<Spinner className=" size-4" />
														<div class=" ">{$i18n.t('Loading...')}</div>
													</div>
												</Loader>
											{/if}
										{/each}
									{/if}
								</div>
							</div>
						{/if}
					</div>
				</div>
			</div>
		</div>
	</Modal>
{/if}
