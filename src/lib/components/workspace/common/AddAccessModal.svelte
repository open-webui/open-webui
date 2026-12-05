<script lang="ts">
	import { getContext } from 'svelte';
	const i18n = getContext('i18n');

	import Modal from '$lib/components/common/Modal.svelte';
	import XMark from '$lib/components/icons/XMark.svelte';
	import MemberSelector from '$lib/components/workspace/common/MemberSelector.svelte';

	export let show = false;
	export let shareUsers = true;
	export let allowGroups = true;
	export let allowTeams = false;
	export let accessGrants: { principal_type: string; principal_id: string }[] = [];
	export let onAdd = (payload: { userIds: string[]; groupIds: string[]; teamIds: string[] }) => {};

	let userIds: string[] = [];
	let groupIds: string[] = [];
	let teamIds: string[] = [];
	let loading = false;

	const submitHandler = () => {
		loading = true;
		onAdd({ userIds, groupIds, teamIds });
		show = false;

		userIds = [];
		groupIds = [];
		teamIds = [];
		loading = false;
	};
</script>

<Modal ariaLabel={$i18n.t('Add Access')} size="sm" bind:show>
	<div>
		<div class="flex justify-between dark:text-base-100 px-4 pt-3 mb-1">
			<div class="self-center text-sm font-medium">
				<div class="flex items-center gap-0.5 shrink-0">
					{$i18n.t('Add Access')}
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

		<div class="flex flex-col md:flex-row w-full px-3 pb-3 md:space-x-4 dark:text-base-200">
			<div class=" flex flex-col w-full sm:flex-row sm:justify-center sm:space-x-6">
				<form
					class="flex flex-col w-full"
					on:submit|preventDefault={() => {
						submitHandler();
					}}
				>
					<div class="flex flex-col w-full h-full pb-2">
						<MemberSelector
							bind:userIds
							bind:groupIds
							bind:teamIds
							includeGroups={allowGroups}
							includeTeams={allowTeams}
							includeUsers={shareUsers}
							includeSessionUser={false}
							{accessGrants}
						/>
					</div>

					<div class="flex justify-end pt-2 text-sm font-normal gap-1.5">
						<button
							class="flex h-7 shrink-0 items-center justify-center gap-1.5 rounded-lg bg-base-900 px-2.5 text-xs font-normal text-base-0 transition hover:bg-base-1000 disabled:opacity-60 dark:bg-base-100 dark:text-base-900 dark:hover:bg-base-0"
							type="submit"
						>
							{$i18n.t('Add')}
						</button>
					</div>
				</form>
			</div>
		</div>
	</div>
</Modal>
