<script lang="ts">
	import { getContext } from 'svelte';

	const i18n = getContext('i18n');

	import { WEBUI_API_BASE_URL, WEBUI_BASE_URL } from '$lib/constants';
	import { resolveLocalizedModelName } from '$lib/utils/localizedContent';

	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import PinSlash from './icons/PinSlash.svelte';

	export let model = null;
	export let shiftKey = false;
	export let onClick = () => {};
	export let onUnpin = () => {};

	let mouseOver = false;
	$: localizedModelName = resolveLocalizedModelName(model, $i18n.language);
</script>

{#if model}
	<!-- svelte-ignore a11y-no-static-element-interactions -->
	<div
		class=" flex justify-center text-base-800 dark:text-base-200 cursor-grab relative group"
		role="listitem"
		data-id={model?.id}
		on:mouseenter={(e) => {
			mouseOver = true;
		}}
		on:mouseleave={(e) => {
			mouseOver = false;
		}}
	>
		<a
			class="grow flex items-center space-x-2 rounded-xl px-2 py-[0.4375rem] group-hover:bg-base-100 dark:group-hover:bg-base-900 transition"
			href="/?model={model?.id}"
			on:click={onClick}
			draggable="true"
		>
			<div class="self-center shrink-0">
				<img
					src={`${WEBUI_API_BASE_URL}/models/model/profile/image?id=${model.id}&lang=${$i18n.language}&v=${model.info?.updated_at}`}
					class=" size-4 rounded"
					alt="logo"
					on:error={(e) => {
						// LICENSE covers this Open WebUI fallback logo.
						// Do not alter, remove, obscure, or replace it except as LICENSE permits:
						// https://docs.openwebui.com/license.
						if (!e.currentTarget.src.endsWith('/favicon.png')) e.currentTarget.src = '/favicon.png';
					}}
				/>
			</div>

			<div class="flex self-center translate-y-[0.5px]">
				<div class=" self-center text-[0.8125rem] leading-5 line-clamp-1">
					{localizedModelName}
				</div>
			</div>
		</a>

		{#if mouseOver && shiftKey && onUnpin}
			<div class="absolute end-5 top-2.5">
				<div class=" flex items-center self-center space-x-1.5">
					<Tooltip content={$i18n.t('Unpin')} className="flex items-center">
						<button
							aria-label={$i18n.t('Unpin')}
							class=" self-center dark:hover:text-base-0 transition"
							on:click={() => {
								onUnpin();
							}}
							type="button"
						>
							<PinSlash className="size-3.5" strokeWidth="1.5" />
						</button>
					</Tooltip>
				</div>
			</div>
		{/if}
	</div>
{/if}
