<script lang="ts">
	import { getContext } from 'svelte';
	const i18n = getContext<typeof import('$lib/i18n').default>('i18n');

	import { WEBUI_API_BASE_URL, WEBUI_BASE_URL } from '$lib/constants';
	import { copyToClipboard } from '$lib/utils';

	import ChevronDown from '$lib/components/icons/ChevronDown.svelte';
	import Clipboard from '$lib/components/icons/Clipboard.svelte';
	import GarbageBin from '$lib/components/icons/GarbageBin.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';

	import { toast } from 'svelte-sonner';
	import dayjs from 'dayjs';

	export let webhook;
	export let expanded = false;

	export let onClick = () => {};
	export let onDelete = () => {};
	export let onUpdate = (changes: { name: string; profile_image_url: string }) => {};

	let name = webhook.name;
	let image = webhook.profile_image_url || '';

	// The server decides whether an external avatar host is fetched.
	$: imageSrc = image.toLowerCase().startsWith('http')
		? `${WEBUI_API_BASE_URL}/channels/webhooks/${webhook.id}/profile/image`
		: image;

	// Notify parent when changes occur
	$: if (name !== webhook.name || image !== (webhook.profile_image_url || '')) {
		onUpdate({ name: name.trim() || webhook.name, profile_image_url: image });
	}

	let filesInputElement;
	let inputFiles;

	const handleImageUpload = () => {
		if (!inputFiles?.length) return;

		const reader = new FileReader();
		reader.onload = (event) => {
			const dataUrl = `${event.target?.result}`;
			const fileType = inputFiles[0]?.type;

			if (['image/gif', 'image/webp'].includes(fileType)) {
				image = dataUrl;
			} else {
				const tempImage = new Image();
				tempImage.src = dataUrl;
				tempImage.onload = () => {
					const canvas = document.createElement('canvas');
					const canvasSize = 100;
					canvas.width = canvasSize;
					canvas.height = canvasSize;

					const context = canvas.getContext('2d');
					const aspectRatio = tempImage.width / tempImage.height;
					const scaledWidth = aspectRatio > 1 ? canvasSize * aspectRatio : canvasSize;
					const scaledHeight = aspectRatio > 1 ? canvasSize : canvasSize / aspectRatio;
					const offsetX = (canvasSize - scaledWidth) / 2;
					const offsetY = (canvasSize - scaledHeight) / 2;

					context.drawImage(tempImage, offsetX, offsetY, scaledWidth, scaledHeight);
					image = canvas.toDataURL('image/webp', 0.8);
				};
			}
			inputFiles = null;
		};
		reader.readAsDataURL(inputFiles[0]);
	};

	const copyUrl = async () => {
		const copied = await copyToClipboard(
			`${WEBUI_API_BASE_URL}/channels/webhooks/${webhook.id}/${webhook.token}`
		);
		if (copied) toast.success($i18n.t('Copied'));
	};
</script>

<input
	bind:this={filesInputElement}
	bind:files={inputFiles}
	type="file"
	hidden
	accept="image/*"
	on:change={handleImageUpload}
/>

<div class="text-xs -mx-1">
	<!-- Row -->
	<button
		type="button"
		aria-expanded={expanded}
		data-focus-row={webhook.id}
		class="w-full flex items-center gap-3 px-3.5 py-3 hover:bg-base-50 dark:hover:bg-base-900 rounded-xl transition"
		on:click={onClick}
	>
		<!-- LICENSE covers this Open WebUI fallback logo.
		Do not alter, remove, obscure, or replace it except as LICENSE permits:
		https://docs.openwebui.com/license. -->
		<img
			src={imageSrc || `${WEBUI_BASE_URL}/static/favicon.png`}
			class="rounded-full size-8 object-cover flex-shrink-0"
			alt=""
		/>
		<div class="flex-1 text-start min-w-0">
			<div class="font-normal text-base-900 dark:text-base-0 truncate">
				{name}
			</div>
			<div class="text-base-500 text-xs">
				{$i18n.t('Created on {{date}}', {
					date: dayjs(webhook.created_at / 1000000)
						.locale($i18n.language)
						.format('MMM D, YYYY')
				})}
				{#if webhook.user?.name}
					{$i18n.t('by {{name}}', { name: webhook.user.name })}
				{/if}
			</div>
		</div>
		<ChevronDown
			className="size-3.5 text-base-400 transition-transform duration-200 {expanded
				? 'rotate-180'
				: ''}"
		/>
	</button>

	<!-- Expanded -->
	{#if expanded}
		<div class="mt-1 mb-3 px-3.5 py-3 border border-base-100 dark:border-base-850 rounded-2xl">
			<div class="flex items-center gap-3">
				<button
					type="button"
					class="shrink-0 rounded-xl overflow-hidden hover:opacity-80 transition"
					aria-label={$i18n.t('Upload profile image')}
					on:click={() => filesInputElement.click()}
				>
					<!-- LICENSE covers this Open WebUI fallback logo.
					Do not alter, remove, obscure, or replace it except as LICENSE permits:
					https://docs.openwebui.com/license. -->
					<img
						src={imageSrc || `${WEBUI_BASE_URL}/static/favicon.png`}
						class="size-8 object-cover"
						alt=""
					/>
				</button>
				<div class="flex-1">
					<label for="webhook-name-{webhook.id}" class="block text-base-500 text-xs"
						>{$i18n.t('Name')}</label
					>
					<input
						id="webhook-name-{webhook.id}"
						type="text"
						class="w-full text-sm bg-transparent outline-none placeholder:text-base-300 dark:placeholder:text-base-700"
						bind:value={name}
						placeholder={$i18n.t('Webhook Name')}
					/>
				</div>
				<div class="flex items-center gap-1">
					<Tooltip content={$i18n.t('Copy URL')}>
						<button
							type="button"
							class="p-1.5 rounded-lg hover:bg-base-100 dark:hover:bg-base-800 transition"
							aria-label={$i18n.t('Copy URL')}
							on:click={copyUrl}
						>
							<Clipboard className="size-4 text-base-500" />
						</button>
					</Tooltip>
					<Tooltip content={$i18n.t('Delete')}>
						<button
							type="button"
							class="p-1.5 rounded-lg hover:bg-base-100 dark:hover:bg-base-800 transition"
							aria-label={$i18n.t('Delete')}
							on:click={onDelete}
						>
							<GarbageBin className="size-4 text-base-500" />
						</button>
					</Tooltip>
				</div>
			</div>
		</div>
	{/if}
</div>
