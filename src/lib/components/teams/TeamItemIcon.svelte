<script lang="ts">
	import { getContext } from 'svelte';

	import { WEBUI_API_BASE_URL } from '$lib/constants';
	import type { TeamItem, TeamItemType } from '$lib/apis/teams';

	import Emoji from '$lib/components/common/Emoji.svelte';
	// Iconoir icons only.
	import FolderAlt from '$lib/components/icons/FolderAlt.svelte';
	import Database from '$lib/components/icons/Database.svelte';
	import ChatLines from '$lib/components/icons/ChatLines.svelte';
	import Tools from '$lib/components/icons/Tools.svelte';
	import Sparkles from '$lib/components/layout/Sidebar/icons/Sparkles.svelte';

	const i18n = getContext<any>('i18n');

	export let type: TeamItemType;
	export let item: TeamItem;
</script>

<!-- A 16px slot: the folder's emoji or the model's picture, otherwise the kind's icon. -->
<span class="flex size-4 shrink-0 items-center justify-center text-base-400 dark:text-base-500">
	{#if type === 'folder'}
		{#if item.icon}<Emoji shortCode={item.icon} className="size-4" />
		{:else}<FolderAlt className="size-3.5" />{/if}
	{:else if type === 'model'}
		<img
			src={`${WEBUI_API_BASE_URL}/models/model/profile/image?id=${encodeURIComponent(item.id)}&lang=${$i18n.language}`}
			class="size-4 rounded"
			alt=""
			on:error={(e) => {
				// LICENSE covers this Open WebUI fallback logo.
				// Do not alter, remove, obscure, or replace it except as LICENSE permits:
				// https://docs.openwebui.com/license.
				if (!(e.currentTarget as HTMLImageElement).src.endsWith('/favicon.png'))
					(e.currentTarget as HTMLImageElement).src = '/favicon.png';
			}}
		/>
	{:else if type === 'knowledge'}
		<Database className="size-3.5" />
	{:else if type === 'prompt'}
		<ChatLines className="size-3.5" />
	{:else if type === 'tool'}
		<Tools className="size-3.5" />
	{:else}
		<Sparkles className="size-3.5" />
	{/if}
</span>
