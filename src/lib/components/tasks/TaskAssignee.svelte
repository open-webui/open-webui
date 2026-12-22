<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import { getContext } from 'svelte';
	import { WEBUI_API_BASE_URL } from '$lib/constants';
	import { user } from '$lib/stores';
	import { getTaskAssignees, type TaskPerson } from '$lib/apis/tasks';
	import Dropdown from '$lib/components/common/Dropdown.svelte';
	import DropdownMenu from '$lib/components/common/DropdownMenu.svelte';
	import Check from '$lib/components/icons/Check.svelte';
	import UserIcon from '$lib/components/icons/User.svelte';

	const i18n = getContext<typeof import('$lib/i18n').default>('i18n');

	export let folderId: string;
	export let assignee: TaskPerson | null;
	export let disabled = false;
	export let show = false;
	export let labeled = false;
	export let onChange: (assignee: TaskPerson | null) => void;

	let query = '';
	let people: TaskPerson[] = [];
	let loading = false;
	let request = 0;

	// Everyone who can edit the folder, searched as you type.
	const load = async () => {
		const id = ++request;
		loading = true;
		const result = await getTaskAssignees(getAccessToken(), folderId, query.trim()).catch(() => []);
		if (id !== request) return;
		people = result.filter((person) => !person.archived_at);
		loading = false;
	};
	$: if (show) void (query, load());

	const pick = (person: TaskPerson | null) => {
		show = false;
		query = '';
		if ((person?.id ?? null) !== (assignee?.id ?? null)) onChange(person);
	};

	$: label = assignee
		? assignee.archived_at
			? `${assignee.name} (${$i18n.t('Archived')})`
			: assignee.name
		: $i18n.t('Unassigned');
</script>

{#snippet avatar(person: TaskPerson | null)}
	{#if person}
		<img
			class="size-4 shrink-0 rounded-full object-cover"
			src={`${WEBUI_API_BASE_URL}/users/${person.id}/profile/image`}
			alt=""
		/>
	{:else}
		<span
			class="flex size-4 shrink-0 items-center justify-center rounded-full border border-dashed border-base-300 text-base-400 dark:border-base-600 dark:text-base-500"
			><UserIcon className="size-2.5" /></span
		>
	{/if}
{/snippet}

{#if disabled}
	<span class="flex shrink-0 items-center gap-1.5" title={label}>
		<span class="flex size-5 items-center justify-center">{@render avatar(assignee)}</span>
		{#if labeled}<span class="truncate text-xs">{label}</span>{/if}
	</span>
{:else}
	<Dropdown
		role="dialog"
		ariaLabel={$i18n.t('Assignee')}
		bind:show
		align="start"
		onOpenChange={() => (query = '')}
	>
		<button
			type="button"
			class="flex min-w-0 shrink-0 items-center gap-1.5 rounded-md transition-colors {labeled
				? 'h-6 px-1 text-xs hover:text-base-900 dark:hover:text-base-0'
				: 'size-5 justify-center hover:bg-base-100 dark:hover:bg-base-800'}"
			aria-label={$i18n.t('Assignee: {{name}}', { name: label })}
			title={labeled ? undefined : label}
		>
			{@render avatar(assignee)}
			{#if labeled}<span class="truncate">{label}</span>{/if}
		</button>
		<DropdownMenu slot="content" className="w-56">
			<div class="flex h-[1.6875rem] items-center gap-2 px-2">
				<input
					class="min-w-0 flex-1 bg-transparent text-[0.8125rem] outline-none placeholder:text-base-400 dark:placeholder:text-base-500"
					aria-label={$i18n.t('Assign to…')}
					placeholder={$i18n.t('Assign to…')}
					bind:value={query}
					on:keydown={(event) => {
						if (event.key === 'Enter' && people[0]) {
							event.preventDefault();
							pick(people[0]);
						}
					}}
				/>
			</div>
			<hr class="border-base-50/30 dark:border-base-800/30" />
			<div role="menu" class="dropdown-items">
				<button
					type="button"
					role="menuitemradio"
					aria-checked={!assignee}
					on:click={() => pick(null)}
				>
					{@render avatar(null)}
					<span class="min-w-0 flex-1 truncate text-start">{$i18n.t('Unassigned')}</span>
					{#if !assignee}<Check className="size-3! shrink-0" />{/if}
				</button>
				{#each people as person (person.id)}
					<button
						type="button"
						role="menuitemradio"
						aria-checked={assignee?.id === person.id}
						on:click={() => pick(person)}
					>
						{@render avatar(person)}
						<span class="min-w-0 flex-1 truncate text-start"
							>{person.name}{#if person.id === $user?.id}{' '}<span
									class="text-base-400 dark:text-base-500">{$i18n.t('You')}</span
								>{/if}</span
						>
						{#if assignee?.id === person.id}<Check className="size-3! shrink-0" />{/if}
					</button>
				{/each}
				{#if loading && !people.length}
					<div class="px-2 py-1 text-xs text-base-400 dark:text-base-500">
						{$i18n.t('Loading...')}
					</div>
				{/if}
			</div>
		</DropdownMenu>
	</Dropdown>
{/if}
