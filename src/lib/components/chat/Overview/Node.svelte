<script lang="ts">
	import { WEBUI_API_BASE_URL } from '$lib/constants';
	import { Handle, Position, type NodeProps } from '@xyflow/svelte';
	import { getContext } from 'svelte';

	import ProfileImage from '../Messages/ProfileImage.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import Heart from '$lib/components/icons/Heart.svelte';
	import { getOutputText } from '../Messages/structuredOutput';
	import { resolveLocalizedModelName } from '$lib/utils/localizedContent';

	const i18n = getContext('i18n');

	type $$Props = NodeProps;
	export let data: $$Props['data'];

	const getMessageContent = (nodeData: any) =>
		getOutputText(nodeData?.message?.output) || nodeData?.message?.content || '';

	$: content = data?.message?.error ? data.message.error.content : getMessageContent(data);
	$: previewContent = typeof content === 'string' ? content.trimStart().slice(0, 300) : content;
	$: isCompacted =
		data?.message?.contextSummary ||
		data?.message?.output?.some(
			(item) => item?.type === 'open_webui:context_compaction' && item?.summary
		);
	$: previewClass = `text-xs mt-0.5 ${isCompacted ? 'line-clamp-1' : 'line-clamp-2'}`;
	$: modelName = data?.model
		? resolveLocalizedModelName(data.model, $i18n.language)
		: data?.message?.modelName || data?.message?.model || 'Assistant';
</script>

<div
	class="px-4 py-3 shadow-md rounded-xl dark:bg-base-1000 bg-base-0 border border-base-100 dark:border-base-900 w-60 h-20 group"
>
	<Tooltip {content} class="w-full" allowHTML={false}>
		{#if data.message.role === 'user'}
			<div class="flex w-full">
				<ProfileImage
					src={`${WEBUI_API_BASE_URL}/users/${data.user.id}/profile/image`}
					className={'size-5 -translate-y-[1px] flex-shrink-0'}
				/>
				<div class="ms-2 flex-1 min-w-0">
					<div class=" flex justify-between items-center">
						<div class="text-xs text-base-1000 dark:text-base-0 font-normal line-clamp-1">
							{data?.user?.name ?? 'User'}
						</div>
					</div>

					{#if data?.message?.error}
						<div class="text-red-500 {previewClass}">
							{previewContent}
						</div>
					{:else}
						<div class="text-base-500 {previewClass}">
							{previewContent}
						</div>
					{/if}
				</div>
			</div>
		{:else}
			<div class="flex w-full">
				<ProfileImage
					src={`${WEBUI_API_BASE_URL}/models/model/profile/image?id=${data.model?.id ?? data.message.model}&lang=${$i18n.language}&v=${data.model?.info?.updated_at}`}
					className={'size-5 -translate-y-[1px] flex-shrink-0 rounded-md!'}
				/>

				<div class="ms-2 flex-1 min-w-0">
					<div class=" flex justify-between items-center">
						<div class="text-xs text-base-1000 dark:text-base-0 font-normal line-clamp-1">
							{modelName}
						</div>

						<button
							class={data?.message?.favorite ? '' : 'hover-reveal'}
							aria-label={data?.message?.favorite
								? $i18n.t('Remove from favorites')
								: $i18n.t('Add to favorites')}
							on:click={() => {
								data.message.favorite = !(data?.message?.favorite ?? false);
							}}
						>
							<Heart
								className="size-3 {data?.message?.favorite
									? 'fill-red-500 stroke-red-500'
									: 'hover:fill-red-500 hover:stroke-red-500'} "
								strokeWidth="2.5"
							/>
						</button>
					</div>

					{#if data?.message?.error}
						<div class="text-red-500 {previewClass}">
							{previewContent}
						</div>
					{:else}
						<div class="text-base-500 {previewClass}">
							{previewContent}
						</div>
					{/if}
				</div>
			</div>
		{/if}
	</Tooltip>
	{#if isCompacted}
		<div
			class="ms-7 mt-0.5 w-fit max-w-[calc(100%-1.75rem)] truncate rounded bg-base-100 px-1.5 text-[10px] leading-4 text-base-500 dark:bg-base-900 dark:text-base-400"
		>
			{$i18n.t('Context compacted')}
		</div>
	{/if}
	<Handle
		type="target"
		position={data?.direction === 'horizontal' ? Position.Left : Position.Top}
		class="w-2 rounded-full dark:bg-base-900"
	/>
	<Handle
		type="source"
		position={data?.direction === 'horizontal' ? Position.Right : Position.Bottom}
		class="w-2 rounded-full dark:bg-base-900"
	/>
</div>
