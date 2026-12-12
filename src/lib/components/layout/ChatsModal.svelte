<script lang="ts">
	import { getContext } from 'svelte';

	import { formatNumber } from '$lib/utils';

	import Modal from '$lib/components/common/Modal.svelte';
	import ChatsList from './ChatsList.svelte';

	const i18n = getContext<typeof import('$lib/i18n').default>('i18n');

	export let show = false;

	export let title = 'Chats';
	export let emptyPlaceholder = '';
	export let shareUrl = false;
	export let showUserInfo = false;
	export let showSearch = true;
	export let readOnly = false;

	export let count: number | null = null;

	export let query = '';

	export let orderBy = 'updated_at';
	export let direction = 'desc'; // 'asc' or 'desc'

	$: if (!show) {
		query = '';
	}

	export let chatList = null;
	export let allChatsLoaded = false;
	export let chatListLoading = false;

	export let onUpdate = () => {};
	export let onDelete: (id: string) => void = () => {};

	export let loadHandler: null | Function = null;
	export let unarchiveHandler: null | Function = null;
	export let unshareHandler: null | Function = null;
</script>

<Modal ariaLabel={title} size="lg" bind:show>
	<div>
		<div class=" flex justify-between dark:text-base-300 px-4 pt-3 pb-1">
			<div class="flex items-center gap-2 text-sm font-medium self-center">
				<div>{title}</div>
				{#if count !== null}
					<div class="text-sm font-medium text-base-500 dark:text-base-500">
						{formatNumber(count)}
					</div>
				{:else if chatList}
					<div class="text-sm font-medium text-base-500 dark:text-base-500">
						{formatNumber(chatList.length)}
					</div>
				{/if}
			</div>
			<button
				aria-label={$i18n.t('Close')}
				class="self-center rounded-lg py-1 text-base-500 transition hover:text-base-700 dark:text-base-400 dark:hover:text-base-200 px-0"
				on:click={() => {
					show = false;
				}}
			>
				<svg
					xmlns="http://www.w3.org/2000/svg"
					viewBox="0 0 20 20"
					fill="currentColor"
					class="size-4"
				>
					<path
						fill-rule="evenodd"
						d="M6.28 5.22a.75.75 0 00-1.06 1.06L8.94 10l-3.72 3.72a.75.75 0 101.06 1.06L10 11.06l3.72 3.72a.75.75 0 101.06-1.06L11.06 10l3.72-3.72a.75.75 0 00-1.06-1.06L10 8.94 6.28 5.22z"
						clip-rule="evenodd"
					/>
				</svg>
			</button>
		</div>

		<div class="px-5 pb-4 dark:text-base-200">
			<ChatsList
				bind:query
				bind:orderBy
				bind:direction
				bind:chatList
				{shareUrl}
				{showUserInfo}
				{showSearch}
				{readOnly}
				{allChatsLoaded}
				{chatListLoading}
				{onUpdate}
				{onDelete}
				{loadHandler}
				{unarchiveHandler}
				{unshareHandler}
				onSelect={() => (show = false)}
			>
				<slot name="footer" slot="footer" />
			</ChatsList>
		</div>
	</div>
</Modal>
