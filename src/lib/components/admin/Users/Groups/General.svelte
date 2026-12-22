<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import { getContext, onMount } from 'svelte';
	import { toast } from 'svelte-sonner';
	import { getModelsConfig } from '$lib/apis/configs';
	import { baseModels, models } from '$lib/stores';
	import ModelSelector from '$lib/components/chat/ModelSelector/Selector.svelte';
	import Textarea from '$lib/components/common/Textarea.svelte';
	import Dropdown from '$lib/components/common/Dropdown.svelte';
	import DropdownMenu from '$lib/components/common/DropdownMenu.svelte';
	import ChevronDown from '$lib/components/icons/ChevronDown.svelte';
	import Check from '$lib/components/icons/Check.svelte';
	import Search from '$lib/components/icons/Search.svelte';
	import SettingsSelect from '$lib/components/common/SettingsSelect.svelte';
	import UserSettingRow from '$lib/components/chat/Settings/UserSettingRow.svelte';

	const i18n = getContext<import('svelte/store').Writable<import('i18next').i18n>>('i18n');

	export let name = '';
	export let description = '';
	export let data: Record<string, any> = {};

	export let groupId: string | undefined = undefined;
	export let groups: import('../Groups.svelte').GroupListItem[] = [];
	export let parent_group_id: string | null = null;
	let parentSearch = '';
	let showParents = false;
	$: selectedParent = groups.find((group) => group.id === parent_group_id);
	$: candidates = groups
		.filter(
			(group) =>
				group.id !== groupId &&
				(!groupId || !group.ancestor_ids.includes(groupId)) &&
				(group.id === parent_group_id ||
					group.path.toLowerCase().includes(parentSearch.toLowerCase()))
		)
		.sort((a, b) => a.path.localeCompare(b.path));
	$: if (!Array.isArray(data?.config?.default_models)) {
		data = { ...data, config: { ...data?.config, default_models: [] } };
	}
	$: modelItems = [
		...$baseModels.map((model) => ({ value: model.id, label: model.name || model.id, model })),
		...(data?.config?.default_models ?? [])
			.filter((id: string) => !$baseModels.some((model) => model.id === id))
			.map((id: string) => ({
				value: id,
				label: id,
				model: { id, name: id, owned_by: 'openai' as const, external: false }
			}))
	];
	let globalDefaultModels: string[] = [];
	onMount(async () => {
		try {
			const modelConfig = await getModelsConfig(getAccessToken());
			globalDefaultModels = modelConfig.DEFAULT_MODELS?.split(',').filter(Boolean) ?? [];
		} catch (error) {
			toast.error(String(error));
		}
	});
	$: {
		inheritedModelIds = globalDefaultModels;
		inheritedModelSource = $i18n.t('Global defaults');
		const seen = new Set<string>();
		let parent = groups.find((group) => group.id === parent_group_id);
		while (parent && !seen.has(parent.id)) {
			seen.add(parent.id);
			if (parent.data?.config?.default_models?.length) {
				inheritedModelIds = parent.data.config.default_models;
				inheritedModelSource = parent.path;
				break;
			}
			parent = groups.find((group) => group.id === parent?.parent_group_id);
		}
	}
	let inheritedModelIds: string[] = [];
	let inheritedModelSource = '';
</script>

<!-- Edit Team's General tab: name and description fields, then the Settings rows. -->
<div class="mt-1 flex w-full flex-col">
	<label for="group-name" class="mb-1 block text-xs text-base-500">{$i18n.t('Name')}</label>
	<input
		id="group-name"
		class="w-full bg-transparent text-sm outline-hidden placeholder:text-base-300 dark:placeholder:text-base-700"
		type="text"
		bind:value={name}
		placeholder={$i18n.t('Group Name')}
		autocomplete="off"
		required
	/>
</div>

<div class="my-2">
	<label for="group-description" class="mb-1 block text-xs text-base-500">
		{$i18n.t('Description')}
	</label>
	<Textarea
		id="group-description"
		ariaLabel={$i18n.t('Description')}
		className="w-full bg-transparent text-sm outline-hidden placeholder:text-base-300 dark:placeholder:text-base-700"
		placeholder={$i18n.t('Group Description')}
		bind:value={description}
	/>
</div>

<div class="mt-3 mb-1 flex flex-col gap-2">
	<UserSettingRow
		label={$i18n.t('Parent group')}
		description={$i18n.t('Members of this group inherit access from its parent groups.')}
		let:labelId
	>
		<Dropdown
			role="dialog"
			ariaLabel={$i18n.t('Parent group')}
			align="end"
			bind:show={showParents}
			contentClass="w-80 max-w-[calc(100vw-2rem)]"
			maxHeight="20rem"
			onOpenChange={(open) => {
				if (!open) parentSearch = '';
			}}
		>
			<!-- SettingsSelect's trigger look. -->
			<button
				id={`${labelId}-control`}
				type="button"
				aria-expanded={showParents}
				class="flex h-7 max-w-56 items-center gap-1.5 rounded-lg border border-base-100/50 bg-base-50/40 ps-2.5 pe-2 text-xs text-base-700 transition-colors dark:border-base-0/[0.04] dark:bg-base-0/[0.03] dark:text-base-300"
			>
				<span class="min-w-0 flex-1 truncate">{selectedParent?.name ?? $i18n.t('No parent')}</span>
				<ChevronDown className="size-3 shrink-0 text-base-400" />
			</button>
			<div slot="content">
				<DropdownMenu className="w-full">
					<div class="flex items-center gap-2 px-2 py-2">
						<Search className="size-3.5 shrink-0 text-base-400" />
						<div class="sr-only" aria-live="polite" aria-atomic="true">
							{#if parentSearch}
								{candidates.length === 0
									? $i18n.t('No groups found')
									: candidates.length === 1
										? $i18n.t('1 item')
										: $i18n.t('{{count}} items', { count: candidates.length })}
							{/if}
						</div>
						<input
							aria-label={$i18n.t('Search parent groups')}
							placeholder={$i18n.t('Search parent groups')}
							class="min-w-0 w-full bg-transparent text-sm outline-hidden"
							bind:value={parentSearch}
						/>
					</div>
					<div role="menu" class="dropdown-items">
						<button
							type="button"
							role="menuitemradio"
							aria-checked={!parent_group_id}
							class="my-1 flex w-full items-center gap-2 rounded-lg px-2 py-2 text-start text-sm hover:bg-base-100 dark:hover:bg-base-800"
							on:click={() => {
								parent_group_id = null;
								showParents = false;
							}}
						>
							<span class="flex-1">{$i18n.t('No parent')}</span>
							{#if !parent_group_id}<Check className="size-4" />{/if}
						</button>
						{#each candidates as candidate (candidate.id)}
							<button
								type="button"
								role="menuitemradio"
								aria-checked={candidate.id === parent_group_id}
								class="relative flex w-full items-center gap-2 rounded-lg py-2 pe-2 text-start text-sm hover:bg-base-100 dark:hover:bg-base-800"
								title={candidate.path}
								on:click={() => {
									parent_group_id = candidate.id;
									showParents = false;
								}}
							>
								{#if candidate.ancestor_ids.length}<span
										aria-hidden="true"
										class="absolute top-0 h-1/2 w-2 border-b border-s border-base-200 dark:border-base-700"
										style:inset-inline-start={`${Math.min(candidate.ancestor_ids.length, 6) * 16 - 4}px`}
									></span>{/if}
								<span
									class="flex-1 truncate"
									style:margin-left={`${Math.min(candidate.ancestor_ids.length, 6) * 16}px`}
									>{candidate.name}</span
								>
								{#if candidate.id === parent_group_id}<Check className="size-4 shrink-0" />{/if}
							</button>
						{:else}<p class="px-2 py-3 text-xs text-base-500">
								{$i18n.t('No groups found')}
							</p>{/each}
					</div>
				</DropdownMenu>
			</div>
		</Dropdown>
	</UserSettingRow>

	<UserSettingRow
		label={$i18n.t('Default models')}
		description={data?.config?.default_models?.length
			? $i18n.t('Leave unset to inherit default models. Personal model selections take precedence.')
			: `${inheritedModelSource}${inheritedModelIds.length ? ': ' : ''}${inheritedModelIds
					.map((id) => $baseModels.find((model) => model.id === id)?.name || id)
					.join(', ')}`}
	>
		<div class="flex min-w-0 max-w-64 items-center justify-end gap-2">
			{#if data?.config?.default_models?.length}
				<button
					type="button"
					class="shrink-0 whitespace-nowrap text-xs text-base-500 hover:text-base-700 dark:hover:text-base-300"
					on:click={() => {
						data = { ...data, config: { ...data.config, default_models: [] } };
					}}
				>
					{$i18n.t('Inherit')}
				</button>
			{/if}
			<div class="min-w-0">
				<ModelSelector
					id="group-defaults"
					items={modelItems}
					bind:values={data.config.default_models}
					multipleEnabled={true}
					compareEnabled={true}
					selectionOnly={true}
					includeHidden={true}
					placeholder={$i18n.t('Inherit')}
					triggerClassName="text-xs"
					align="end"
				/>
			</div>
		</div>
	</UserSettingRow>

	<UserSettingRow label={$i18n.t('Who can share to this group')} let:labelId>
		<SettingsSelect
			id={`${labelId}-control`}
			aria-labelledby={labelId}
			value={String(data?.config?.share ?? 'members')}
			on:change={(e) => {
				const value = (e.target as HTMLSelectElement).value;
				data.config = {
					...(data?.config ?? {}),
					share: value === 'true' ? true : value === 'false' ? false : value
				};
			}}
		>
			<option value="false">{$i18n.t('No one')}</option>
			<option value="members">{$i18n.t('Members')}</option>
			<option value="true">{$i18n.t('Anyone')}</option>
		</SettingsSelect>
	</UserSettingRow>
</div>
