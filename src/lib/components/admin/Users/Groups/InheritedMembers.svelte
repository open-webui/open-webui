<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import { getContext } from 'svelte';
	import { getGroupMembers } from '$lib/apis/groups';
	import { WEBUI_API_BASE_URL } from '$lib/constants';
	import Pagination from '$lib/components/common/Pagination.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import FilterMenu from '$lib/components/workspace/common/FilterMenu.svelte';
	import Search from '$lib/components/icons/Search.svelte';
	const i18n = getContext<import('svelte/store').Writable<import('i18next').i18n>>('i18n');
	export let groupId: string;
	export let groups: import('../Groups.svelte').GroupListItem[] = [];
	export let membership = 'inherited';
	let query = '';
	let page = 1;
	$: members = getGroupMembers(getAccessToken(), groupId, 'inherited', query, page);
</script>

<div class="flex h-full min-h-0 w-full min-w-0 flex-col">
	<div class="sr-only" aria-live="polite" aria-atomic="true">
		{#await members catch error}{String(error)}{/await}
	</div>

	<!-- The Users tab's toolbar. -->
	<div class="flex h-8 w-full shrink-0 items-center gap-2">
		<div class="flex min-w-0 flex-1 items-center">
			<div class="me-3 ms-1 self-center"><Search className="size-3.5" /></div>
			<input
				class="w-full rounded-e-xl bg-transparent py-1 text-sm outline-hidden"
				aria-label={$i18n.t('Search inherited members')}
				placeholder={$i18n.t('Search')}
				bind:value={query}
				on:input={() => {
					page = 1;
				}}
			/>
		</div>
		<!-- The Users tab's FilterMenu, with only its Members section. -->
		<FilterMenu
			sections={[
				{
					label: $i18n.t('Members'),
					value: membership,
					items: [
						{ value: 'members', label: $i18n.t('Members') },
						{ value: 'inherited', label: $i18n.t('Inherited') }
					],
					onChange: (value) => (membership = value)
				}
			]}
		/>
	</div>
	{#await members}
		<div class="my-10 flex justify-center" role="status" aria-label={$i18n.t('Loading...')}>
			<Spinner className="size-4" />
		</div>
	{:then result}
		<p class="shrink-0 px-2 pb-2 text-[0.6875rem] text-base-500 dark:text-base-400">
			{$i18n.t('Inherited members are managed in their directly assigned groups.')}
		</p>
		{#if result.items.length > 0}
			<!-- The Users tab's column labels and rows. -->
			<div
				class="flex w-full shrink-0 items-center gap-2 px-2 pb-2 text-xs text-base-400 dark:text-base-600"
			>
				<div class="min-w-0 flex-1">{$i18n.t('Name')}</div>
				<div class="w-40 shrink-0">{$i18n.t('Inherited via')}</div>
			</div>
			<div class="min-h-0 flex-1 overflow-y-auto">
				<ul class="flex flex-col" aria-label={$i18n.t('Inherited')}>
					{#each result.items as member (member.id)}
						<li class="flex min-h-7 w-full items-center gap-2 rounded-xl px-2 py-1">
							<div class="flex min-w-0 flex-1 items-center gap-2">
								<img
									class="size-5 shrink-0 rounded-full object-cover"
									src={`${WEBUI_API_BASE_URL}/users/${member.id}/profile/image`}
									alt=""
								/>
								<span
									class="min-w-0 shrink truncate text-[0.8125rem] leading-5 text-base-800 dark:text-base-200"
									>{member.name}</span
								>
								{#if member.archived_at}
									<span class="shrink-0 text-[0.6875rem] leading-5 text-base-500 dark:text-base-400"
										>{$i18n.t('Archived')}</span
									>
								{/if}
								<span
									class="min-w-0 flex-1 truncate text-[0.6875rem] leading-5 text-base-400 dark:text-base-500"
									>{member.email}</span
								>
							</div>
							<div class="flex w-40 shrink-0 flex-col">
								{#each member.via_group_ids as id}
									<a
										class="truncate text-xs text-base-600 transition hover:text-base-900 dark:text-base-300 dark:hover:text-base-0"
										href={`/settings/admin/groups/${encodeURIComponent(id)}`}
										title={groups.find((group) => group.id === id)?.path || id}
									>
										{groups.find((group) => group.id === id)?.path || id}
									</a>
								{/each}
							</div>
						</li>
					{/each}
				</ul>
			</div>
		{:else}
			<div class="py-10 text-center text-xs text-base-500">
				{$i18n.t('No inherited members')}
			</div>
		{/if}
		{#if result.total > 30}
			<div class="shrink-0">
				<Pagination bind:page count={result.total} perPage={30} />
			</div>
		{/if}
	{:catch error}
		<p class="py-4 text-center text-xs text-red-500">{String(error)}</p>
	{/await}
</div>
