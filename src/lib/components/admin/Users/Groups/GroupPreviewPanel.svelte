<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import { getContext } from 'svelte';
	import { getGroupPreview } from '$lib/apis/groups';
	import { getUserPreview } from '$lib/apis/users';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import TeamItemIcon from '$lib/components/teams/TeamItemIcon.svelte';

	const i18n = getContext<import('svelte/store').Writable<import('i18next').i18n>>('i18n');

	export let groupId: string = '';
	// Or one user's access, across all their groups.
	export let userId: string = '';

	let loading = true;
	let preview: any = null;
	let error: string = '';

	$: if (groupId || userId) {
		loadPreview();
	}

	const loadPreview = async () => {
		loading = true;
		error = '';
		try {
			preview = userId
				? await getUserPreview(getAccessToken(), userId)
				: await getGroupPreview(getAccessToken(), groupId);
		} catch (e) {
			error = String(e);
		} finally {
			loading = false;
		}
	};

	// Literal $i18n.t calls, so i18n:parse keeps the keys.
	$: sections = preview
		? [
				{
					type: 'model' as const,
					label: $i18n.t('Models'),
					empty: $i18n.t('No models accessible'),
					...preview.models
				},
				{
					type: 'knowledge' as const,
					label: $i18n.t('Knowledge'),
					empty: $i18n.t('No knowledge bases accessible'),
					...preview.knowledge
				},
				{
					type: 'tool' as const,
					label: $i18n.t('Tools'),
					empty: $i18n.t('No tools accessible'),
					...preview.tools
				}
			]
		: [];
</script>

<!-- The team Overview's groups: a muted label, then icon-and-name rows. -->
{#if loading}
	<div class="my-10 flex justify-center"><Spinner className="size-4" /></div>
{:else if error}
	<p role="alert" class="py-4 text-center text-xs text-red-500">{error}</p>
{:else if preview}
	<div class="flex flex-col gap-4">
		{#each sections as section (section.type)}
			<section>
				<div class="flex h-6 items-center justify-between gap-2">
					<h3 class="text-xs text-base-400 dark:text-base-500">{section.label}</h3>
					{#if section.total > section.items.length}
						<span class="text-[0.6875rem] text-base-400 dark:text-base-500">
							{$i18n.t('{{count}} of {{total}} accessible', {
								count: section.items.length,
								total: section.total
							})}
						</span>
					{/if}
				</div>
				{#if section.items.length}
					<ul class="py-0.5">
						{#each section.items as item (item.id)}
							<li
								class="flex min-h-8 items-center gap-2 py-[0.375rem] text-[0.8125rem] leading-5 text-base-800 dark:text-base-200"
							>
								<TeamItemIcon type={section.type} {item} />
								<span class="min-w-0 truncate">{item.name}</span>
							</li>
						{/each}
					</ul>
				{:else}
					<p class="py-1.5 text-[0.8125rem] text-base-500 dark:text-base-400">{section.empty}</p>
				{/if}
			</section>
		{/each}
	</div>
{/if}
