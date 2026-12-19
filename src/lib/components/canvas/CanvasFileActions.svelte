<script lang="ts">
	import type i18nType from '$lib/i18n';
	import { getContext } from 'svelte';
	import { toast } from 'svelte-sonner';

	import { user } from '$lib/stores';
	import { getFileContentById } from '$lib/apis/files';
	import type { CanvasNode } from '$lib/apis/canvases';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import Download from '$lib/components/icons/Download.svelte';
	import LinkSlash from '$lib/components/icons/LinkSlash.svelte';
	import type { CanvasContext } from './elements';

	export let id: string;
	export let node: CanvasNode;

	const i18n: typeof i18nType = getContext('i18n');
	const canvas = getContext<CanvasContext>('canvas');
	const buttonClass =
		'nodrag flex size-5 items-center justify-center rounded-md bg-base-900/80 text-white';

	const download = async () => {
		const data = await getFileContentById(node.file!).catch(() => null);
		if (!data) {
			toast.error($i18n.t('Download failed'));
			return;
		}
		const link = document.createElement('a');
		link.href = URL.createObjectURL(new Blob([data]));
		link.download = node.name ?? node.label ?? 'file';
		link.click();
		URL.revokeObjectURL(link.href);
	};
</script>

{#if node.source && canvas.canEdit}
	<!-- The path is on someone's own machine, so only they see it. -->
	<Tooltip
		content={node.source.user === $user?.id
			? `${$i18n.t('Stop updating from this file')}: ${node.source.path}`
			: $i18n.t('Stop updating from this file')}
	>
		<button
			type="button"
			class={buttonClass}
			aria-label={$i18n.t('Stop updating from this file')}
			on:click={() => canvas.updateNode(id, { source: undefined })}
		>
			<LinkSlash className="size-3" />
		</button>
	</Tooltip>
{/if}
<Tooltip content={$i18n.t('Download')}>
	<button type="button" class={buttonClass} aria-label={$i18n.t('Download')} on:click={download}>
		<Download className="size-3" />
	</button>
</Tooltip>
