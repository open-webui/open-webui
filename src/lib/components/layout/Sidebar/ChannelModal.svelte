<script lang="ts">
	import { getContext, createEventDispatcher, onMount } from 'svelte';
	const i18n = getContext<any>('i18n');

	import { toast } from 'svelte-sonner';
	import { closePageTabs } from '$lib/stores/chatViewStates';

	import {
		createNewChannel,
		deleteChannelById,
		updateChannelAccessGrants
	} from '$lib/apis/channels';
	import { user } from '$lib/stores';

	import Spinner from '$lib/components/common/Spinner.svelte';
	import Modal from '$lib/components/common/Modal.svelte';
	import AccessControl from '$lib/components/workspace/common/AccessControl.svelte';
	import DeleteConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import XMark from './icons/XMark.svelte';
	import MemberSelector from '$lib/components/workspace/common/MemberSelector.svelte';
	import Visibility from '$lib/components/workspace/common/Visibility.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import WebhooksModal from '$lib/components/channel/WebhooksModal.svelte';

	export let show = false;
	export let onSubmit: Function = () => {};
	export let onUpdate: Function = () => {};

	export let channel: any = null;
	export let edit = false;

	let channelTypes = ['group', 'dm'];
	let type = '';
	let name = '';

	let isPrivate = null;
	let accessGrants: any[] = [];

	let groupIds = [];
	let userIds = [];

	let loading = false;

	$: if (name) {
		name = name.replace(/\s/g, '-').toLocaleLowerCase();
	}

	$: onTypeChange(type);

	const onTypeChange = (type) => {
		if (type === 'group') {
			if (isPrivate === null) {
				isPrivate = true;
			}
		} else {
			isPrivate = null;
		}
	};

	const submitHandler = async () => {
		if (loading) return;
		loading = true;
		if (name.length > 128) {
			toast.error($i18n.t('Channel name must be less than 128 characters'));
			loading = false;
			return;
		}

		await onSubmit({
			type: type,
			name: name.replace(/\s/g, '-'),
			is_private: type === 'group' ? (isPrivate ?? true) : null,
			...(!edit ? { access_grants: type === '' ? accessGrants : [] } : {}),
			group_ids: groupIds,
			user_ids: userIds
		});
		show = false;
		loading = false;
	};

	const init = () => {
		if ($user?.role === 'admin') {
			channelTypes = ['', 'group', 'dm'];
		} else {
			channelTypes = ['group', 'dm'];
		}

		type = channel?.type ?? channelTypes[0];

		if (channel) {
			name = channel?.name ?? '';
			if (type === 'group') {
				isPrivate = typeof channel?.is_private === 'boolean' ? channel.is_private : true;
			} else {
				isPrivate = null;
			}
			accessGrants = structuredClone(channel?.access_grants ?? []);
			userIds = channel?.user_ids ?? [];
		}
	};

	$: if (show) {
		init();
	} else {
		resetHandler();
	}

	let showDeleteConfirmDialog = false;
	let showWebhooksModal = false;

	const deleteHandler = async () => {
		showDeleteConfirmDialog = false;
		if (!channel?.id) {
			show = false;
			return;
		}

		const channelId = channel.id;

		const res = await deleteChannelById(localStorage.token, channelId).catch((error) => {
			toast.error(error.message);
		});

		if (res) {
			toast.success($i18n.t('Channel deleted successfully'));
			onUpdate();

			closePageTabs(`/channels/${channelId}`);
		}

		show = false;
	};

	const resetHandler = () => {
		type = '';
		name = '';
		accessGrants = [];
		userIds = [];
	};
</script>

<Modal ariaLabel={edit ? $i18n.t('Edit Channel') : $i18n.t('Create Channel')} size="md" bind:show>
	<div>
		<div class=" flex justify-between dark:text-base-300 px-4 pt-3 pb-1">
			<div class=" text-sm self-center">
				{#if edit}
					{$i18n.t('Edit Channel')}
				{:else}
					{$i18n.t('Create Channel')}
				{/if}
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
					{#if !edit}
						<div class="flex flex-col w-full mt-2 mb-1">
							<label for="channel-type" class="block mb-1 text-xs text-base-500"
								>{$i18n.t('Channel Type')}</label
							>

							<div class="flex-1">
								<Tooltip
									content={type === 'dm'
										? $i18n.t('A private conversation between you and selected users')
										: type === 'group'
											? $i18n.t('A collaboration channel where people join as members')
											: $i18n.t(
													'A discussion channel where access is controlled by groups and permissions'
												)}
									placement="top-start"
								>
									<select
										id="channel-type"
										class="w-full text-sm bg-transparent placeholder:text-base-300 dark:placeholder:text-base-700 outline-hidden"
										bind:value={type}
									>
										{#each channelTypes as channelType, channelTypeIdx (channelType)}
											<option value={channelType} selected={channelTypeIdx === 0}>
												{#if channelType === 'group'}
													{$i18n.t('Group Channel')}
												{:else if channelType === 'dm'}
													{$i18n.t('Direct Message')}
												{:else if channelType === ''}
													{$i18n.t('Channel')}
												{/if}
											</option>
										{/each}
									</select>
								</Tooltip>
							</div>
						</div>
					{/if}

					<div class=" text-base-300 dark:text-base-700 text-xs">
						{#if type === ''}
							{$i18n.t('Discussion channel where access is based on groups and permissions')}
						{:else if type === 'group'}
							{$i18n.t('Collaboration channel where people join as members')}
						{:else if type === 'dm'}
							{$i18n.t('Private conversation between selected users')}
						{/if}
					</div>

					<div class="flex flex-col w-full mt-2">
						<label for="channel-name" class="block mb-1 text-xs text-base-500">
							{$i18n.t('Channel Name')}
							<span class="text-xs text-base-200 dark:text-base-800 ml-0.5">
								{#if type === 'dm'}{$i18n.t('Optional')}{/if}
							</span>
						</label>

						<div class="flex-1">
							<input
								id="channel-name"
								class="w-full text-sm bg-transparent placeholder:text-base-300 dark:placeholder:text-base-700 outline-hidden"
								type="text"
								bind:value={name}
								placeholder={`${$i18n.t('new-channel')}`}
								autocomplete="off"
								required={type !== 'dm'}
								max="100"
							/>
						</div>
					</div>

					{#if type !== 'dm'}
						<div class="-mx-2 mb-1 mt-2.5 px-2" inert={loading} aria-busy={loading}>
							{#if type === ''}
								<AccessControl
									bind:accessGrants
									accessRoles={['read', 'write']}
									onChange={async (grants) => {
										if (edit && channel?.id) {
											const item = channel;
											loading = true;
											try {
												await updateChannelAccessGrants(localStorage.token, item.id, grants);
												item.access_grants = structuredClone(grants);
												if (channel === item) accessGrants = item.access_grants;
												toast.success($i18n.t('Saved'));
												onUpdate();
											} catch (error) {
												if (channel === item)
													accessGrants = structuredClone(item.access_grants ?? []);
												toast.error(`${error}`);
											} finally {
												loading = false;
											}
										}
									}}
								/>
							{:else if type === 'group'}
								<Visibility
									state={isPrivate ? 'private' : 'public'}
									onChange={(value: string) => {
										isPrivate = value === 'private';
									}}
								/>
							{/if}
						</div>
					{/if}

					{#if ['dm'].includes(type)}
						<div class="">
							<MemberSelector bind:userIds includeGroups={false} />
						</div>
					{/if}

					{#if edit}
						<div class="flex w-full mt-2 items-center justify-between">
							<div class="text-xs text-base-500">{$i18n.t('Webhooks')}</div>

							<button
								class="text-xs bg-transparent placeholder:text-base-300 dark:placeholder:text-base-700 outline-hidden text-left"
								type="button"
								on:click={() => {
									showWebhooksModal = true;
								}}
							>
								{$i18n.t('Manage')}
							</button>
						</div>
					{/if}

					<div class="flex justify-end pt-3 text-sm font-normal gap-1.5">
						{#if edit}
							<button
								class="flex h-7 shrink-0 items-center justify-center gap-1.5 rounded-lg px-2.5 text-xs font-normal transition disabled:opacity-60 dark:bg-base-1000 dark:hover:bg-base-1000/90 dark:text-base-0 bg-base-0 text-base-1000 hover:bg-base-100 flex-row"
								type="button"
								on:click={() => {
									showDeleteConfirmDialog = true;
								}}
							>
								{$i18n.t('Delete')}
							</button>
						{/if}

						<button
							class="flex h-7 shrink-0 items-center justify-center gap-1.5 rounded-lg bg-base-900 px-2.5 text-xs font-normal text-base-0 transition hover:bg-base-1000 disabled:opacity-60 dark:bg-base-100 dark:text-base-900 dark:hover:bg-base-0 disabled:cursor-not-allowed"
							type="submit"
							disabled={loading}
						>
							{#if edit}
								{$i18n.t('Update')}
							{:else}
								{$i18n.t('Create')}
							{/if}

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

<DeleteConfirmDialog
	bind:show={showDeleteConfirmDialog}
	title={$i18n.t('Delete channel?')}
	confirmLabel={$i18n.t('Delete')}
	on:confirm={() => {
		deleteHandler();
	}}
>
	<div class=" text-sm text-base-500 flex-1 line-clamp-3 [overflow-wrap:anywhere]">
		{$i18n.t('This will delete')} <span class="  font-normal">{name}</span>.
	</div>
</DeleteConfirmDialog>

<WebhooksModal bind:show={showWebhooksModal} {channel} />
