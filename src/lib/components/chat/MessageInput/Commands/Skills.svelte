<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	export let modelId: string | null = null;
	import { resolveLocalizedResource } from '$lib/utils/localizedContent';
	import { getContext, onDestroy } from 'svelte';
	import type { Readable, Writable } from 'svelte/store';
	import { getSkillItems } from '$lib/apis/skills';
	import { listMachineSkills, resolveMachineTarget, type MachineSkill } from '$lib/apis/machines';
	import { settings, machines, selectedFolder, user } from '$lib/stores';
	import { folderSessionId } from '$lib/utils/chatId';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import Cube from '$lib/components/icons/Cube.svelte';
	import { getChatContext } from '$lib/components/chat/context';

	const { chatId } = getChatContext();

	const i18n = getContext('i18n');

	export let query = '';
	export let selectedMachineId: Readable<string | null>;
	export let machineSkills: Writable<any[]>;
	export let onSelect = (e) => {};

	let selectedIdx = 0;
	export let filteredItems = [];

	let searchDebounceTimer: ReturnType<typeof setTimeout>;

	$: if (query !== undefined) {
		clearTimeout(searchDebounceTimer);
		searchDebounceTimer = setTimeout(() => {
			getItems();
		}, 200);
	}

	onDestroy(() => {
		clearTimeout(searchDebounceTimer);
	});

	const getItems = async () => {
		const [res, machineItems] = await Promise.all([
			getSkillItems(getAccessToken(), query).catch(() => null),
			getMachineItems(query)
		]);
		filteredItems = [...(res?.items ?? []), ...machineItems];
	};

	const getMachineItems = async (query = ''): Promise<MachineSkill[]> => {
		const target = resolveMachineTarget($selectedMachineId, $machines ?? [], getAccessToken(), {
			chatId:
				$chatId ||
				($selectedFolder?.id && $user?.id ? folderSessionId($selectedFolder.id, $user.id) : null),
			modelId: modelId
		});
		const items = await listMachineSkills(target).catch(() => []);
		machineSkills.set(items);
		const q = query.trim().toLowerCase();
		return q
			? items.filter((skill) => `${skill.name} ${skill.description}`.toLowerCase().includes(q))
			: items;
	};

	$: if (query) {
		selectedIdx = 0;
	}

	export const selectUp = () => {
		selectedIdx = Math.max(0, selectedIdx - 1);
	};

	export const selectDown = () => {
		selectedIdx = Math.min(selectedIdx + 1, filteredItems.length - 1);
	};

	export const select = async () => {
		const skill = filteredItems[selectedIdx];
		if (skill) {
			onSelect({ type: 'skill', data: skill });
		}
	};

	const escapeTooltipText = (value = '') =>
		String(value)
			.replaceAll('&', '&amp;')
			.replaceAll('<', '&lt;')
			.replaceAll('>', '&gt;')
			.replaceAll('"', '&quot;')
			.replaceAll("'", '&#39;');

	const getTooltipContent = (skill) => {
		const name = escapeTooltipText(resolveLocalizedResource(skill, $i18n.language));
		const description = escapeTooltipText(
			resolveLocalizedResource(skill, $i18n.language, 'description')
		);

		return `<div class="max-w-80 whitespace-normal text-start leading-snug">
			<span class="break-words font-normal">${name}</span>${description ? `: <span class="break-words opacity-80">${description}</span>` : ''}
		</div>`;
	};
</script>

<div class="app-muted mb-0.5 px-2 pt-1 pb-0.5 text-[0.625rem] leading-none">
	{$i18n.t('Skills')}
</div>

{#if filteredItems.length > 0}
	{#each filteredItems as skill, skillIdx}
		<Tooltip
			content={getTooltipContent(skill)}
			allowHTML={true}
			placement="top-start"
			tippyOptions={{ maxWidth: '20rem' }}
		>
			<button
				class="flex h-6 w-full items-center rounded-xl px-2 text-start text-[0.8125rem] transition-colors duration-75 hover:bg-base-50/40 dark:hover:bg-base-800/40 {skillIdx ===
				selectedIdx
					? 'app-interactive-active selected-command-option-button'
					: ''}"
				type="button"
				on:click={() => {
					onSelect({ type: 'skill', data: skill });
				}}
				on:mousemove={() => {
					selectedIdx = skillIdx;
				}}
				on:focus={() => {}}
				data-selected={skillIdx === selectedIdx}
			>
				<div class="flex w-full min-w-0 items-center gap-2">
					<div class="app-icon-muted flex w-4 shrink-0 items-center justify-center">
						<Cube className="size-3.5" />
					</div>
					<div class="truncate min-w-0 flex-1">
						{resolveLocalizedResource(skill, $i18n.language)}
					</div>
					<div class="app-muted max-w-24 shrink-0 truncate text-[0.625rem]">
						{skill.source === 'machine' ? $i18n.t('Machine') : skill.id}
					</div>
				</div>
			</button>
		</Tooltip>
	{/each}
{/if}
