<script lang="ts">
	import { getContext, onMount, tick } from 'svelte';
	import { fly } from 'svelte/transition';

	import {
		canUseArtifacts,
		canUseCanvas,
		canUseNotes,
		config,
		user,
		tools as _tools,
		mobile,
		knowledge,
		visibleControls
	} from '$lib/stores';
	import { getKnowledgeBases } from '$lib/apis/knowledge';

	import { createPicker } from '$lib/utils/google-drive-picker';

	import Dropdown from '$lib/components/common/Dropdown.svelte';
	import DropdownMenu from '$lib/components/common/DropdownMenu.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import DocumentArrowUp from '$lib/components/icons/DocumentArrowUp.svelte';
	import DocumentDuplicate from '$lib/components/icons/DocumentDuplicate.svelte';
	import Camera from '$lib/components/icons/Camera.svelte';
	import Viewfinder from '$lib/components/icons/Viewfinder.svelte';
	import Note from '$lib/components/icons/Note.svelte';
	import Clip from '$lib/components/icons/Clip.svelte';
	import ChatBubbleOval from '$lib/components/icons/ChatBubbleOval.svelte';
	import Refresh from '$lib/components/icons/Refresh.svelte';
	import ClockRotateRight from '$lib/components/icons/ClockRotateRight.svelte';
	import Database from '$lib/components/icons/Database.svelte';
	import ChevronRight from '$lib/components/icons/ChevronRight.svelte';
	import ChevronLeft from '$lib/components/icons/ChevronLeft.svelte';
	import Chats from './InputMenu/Chats.svelte';
	import Files from './InputMenu/Files.svelte';
	import Library from './InputMenu/Library.svelte';
	import Knowledge from './InputMenu/Knowledge.svelte';
	import AttachWebpageModal from './AttachWebpageModal.svelte';
	import GlobeAlt from '$lib/components/icons/GlobeAlt.svelte';
	import Mic from '$lib/components/icons/Mic.svelte';
	import NotesIcon from '$lib/components/layout/Sidebar/icons/Notes.svelte';
	import CursorArrowRays from '$lib/components/icons/CursorArrowRays.svelte';

	const i18n: any = getContext('i18n');

	export let chatId: string = '';
	export let files = [];

	export let selectedModels: string[] = [];
	export let fileUploadCapableModels: string[] = [];
	export let visionCapableModels: string[] = [];

	export let screenCaptureHandler: Function;
	export let uploadFilesHandler: Function;
	export let inputFilesHandler: Function;

	export let uploadGoogleDriveHandler: Function;
	export let uploadOneDriveHandler: Function;

	export let onUpload: Function;
	export let onClose: Function;
	export let toolApprovalMode = 'full';
	export let onToolApprovalModeChange: Function = () => {};
	// Audio recording actions; the composer decides where the recording goes.
	export let recordActions: {
		record: () => void;
		captureAudio: () => void;
	} | null = null;

	export let show = false;
	export let tab = '';
	export let closeOnOutsideClick = true;
	$: if (!show) tab = '';
	$: hasInternalList = [
		'tools',
		'skills',
		'image',
		'video',
		'files',
		'library',
		'knowledge',
		'chats',
		'terminal',
		'directory'
	].includes(tab);
	$: searchLabel = {
		tools: $i18n.t('Tools'),
		skills: $i18n.t('Skills'),
		image: $i18n.t('Image model'),
		video: $i18n.t('Video model'),
		files: $i18n.t('Files'),
		library: $i18n.t('Library'),
		knowledge: $i18n.t('Knowledge'),
		chats: $i18n.t('Chats'),
		directory: $i18n.t('Working Directory')
	}[tab];

	$: showImageCapture = visionCapableModels.length > 0 && $visibleControls['chat.capture'];
	$: showCapture = showImageCapture || !!recordActions;

	let showAttachWebpageModal = false;
	$: showAddContext =
		$visibleControls['chat.attach_webpage'] ||
		$visibleControls['chat.attach_files'] ||
		(($canUseNotes || $canUseCanvas || $canUseArtifacts) &&
			$visibleControls['chat.attach_notes']) ||
		$visibleControls['chat.attach_knowledge'] ||
		$visibleControls['chat.reference_chats'] ||
		(fileUploadEnabled &&
			($config?.features?.enable_google_drive_integration ||
				($config?.features?.enable_onedrive_integration &&
					($config?.features?.enable_onedrive_personal ||
						$config?.features?.enable_onedrive_business))));
	$: toolApprovalModes = [
		{
			value: 'full',
			label: $i18n.t('Full access'),
			description: $i18n.t('Run tools without asking for approval.')
		},
		{
			value: 'ask',
			label: $i18n.t('Ask for approval'),
			description: $i18n.t('Stop before each tool call until you allow or deny it.')
		},
		...($config?.features?.enable_tool_permissions_auto
			? [
					{
						value: 'auto',
						label: $i18n.t('Auto'),
						description: $i18n.t('settings.chat.toolPermissionsAuto.description')
					}
				]
			: [])
	];

	let fileUploadEnabled = true;
	$: fileUploadEnabled =
		fileUploadCapableModels.length === selectedModels.length &&
		($user?.role === 'admin' || $user?.permissions?.chat?.file_upload);

	let webUploadEnabled = true;
	$: webUploadEnabled = $user?.role === 'admin' || ($user?.permissions?.chat?.web_upload ?? true);
	$: toolPermissionsEnabled = $config?.features?.enable_tool_permissions ?? false;

	$: if (!fileUploadEnabled && files.some((file) => file.type !== 'text')) {
		files = files.filter((file) => file.type === 'text');
	}

	const detectMobile = () => {
		const userAgent = navigator.userAgent || navigator.vendor || window.opera;
		return /android|iphone|ipad|ipod|windows phone/i.test(userAgent);
	};

	const handleFileChange = (event) => {
		const inputFiles = Array.from(event.target?.files);
		if (inputFiles && inputFiles.length > 0) {
			console.log(inputFiles);
			inputFilesHandler(inputFiles);
		}
	};

	let menuElement: HTMLElement;
	let previousTab = '';
	let triggerIndex = 0;
	const tabTriggers: Record<string, { parentTab: string; index: number }> = {};

	const getMenuItems = () =>
		[...menuElement.querySelectorAll<HTMLElement>('[role^="menuitem"]:not([disabled])')].filter(
			(item) => item.getClientRects().length > 0
		);

	const focusTabItem = async (fromTab: string) => {
		const isBack = tabTriggers[fromTab]?.parentTab === tab;
		if (!isBack) tabTriggers[tab] = { parentTab: fromTab, index: triggerIndex };
		await tick();
		getMenuItems()[isBack ? tabTriggers[fromTab].index : 0]?.focus();
	};

	$: if (tab !== previousTab) {
		if (show && menuElement.contains(document.activeElement)) focusTabItem(previousTab);
		previousTab = tab;
	}

	const onSelect = (item) => {
		if (files.find((f) => f.id === item.id)) {
			return;
		}
		files = [
			...files,
			{
				...item,
				status: 'processed'
			}
		];

		show = false;
	};
</script>

<AttachWebpageModal
	bind:show={showAttachWebpageModal}
	onSubmit={(e) => {
		onUpload(e);
	}}
/>

<!-- Hidden file input used to open the camera on mobile -->
<input
	id="camera-input"
	type="file"
	accept="image/*"
	capture="environment"
	on:change={handleFileChange}
	class="hidden"
/>

<Dropdown
	role={searchLabel ? 'dialog' : 'menu'}
	ariaLabel={searchLabel}
	bind:show
	{closeOnOutsideClick}
	visualViewportAware
	maxHeight={hasInternalList ? '18rem' : undefined}
	contentClass="flex flex-col overflow-hidden!"
	onOpenChange={(state) => {
		if (state === false) {
			onClose();
		}
	}}
>
	<Tooltip content={$i18n.t('More')}>
		<slot />
	</Tooltip>

	<!-- svelte-ignore a11y-no-static-element-interactions -->
	<div
		slot="content"
		bind:this={menuElement}
		class="flex min-h-0 flex-col"
		on:click|capture={(event) => {
			// Safari does not focus a clicked button.
			triggerIndex = getMenuItems().findIndex((item) => item.contains(event.target as Node));
		}}
		on:keydown={(event) => {
			if (event.key === 'Escape' && tab !== '') {
				event.stopPropagation();
				getMenuItems()[0]?.click();
			}
		}}
	>
		<DropdownMenu
			className="w-70 min-h-0 transition {hasInternalList
				? 'flex flex-col overflow-hidden'
				: 'overflow-y-auto overflow-x-hidden scrollbar-thin'}"
		>
			{#if tab === ''}
				<div in:fly={{ x: -20, duration: 150 }}>
					{#if toolPermissionsEnabled}
						<button
							role="menuitem"
							class="flex gap-2 w-full items-center h-[1.6875rem] px-2 text-[0.8125rem] font-normal cursor-pointer hover:bg-base-50/40 dark:hover:bg-base-800/40 rounded-xl text-start"
							on:click={() => {
								tab = 'tool_permissions';
							}}
						>
							<svg
								class="size-3.5 shrink-0"
								viewBox="0 0 24 24"
								fill="none"
								stroke="currentColor"
								stroke-width="1.5"
								stroke-linecap="round"
								stroke-linejoin="round"
							>
								<path d="M12 22C12 22 20 18 20 12V5L12 2L4 5V12C4 18 12 22 12 22Z" />
							</svg>

							<div class="flex items-center w-full justify-between min-w-0">
								<div class="line-clamp-1">
									{$i18n.t('Tool Permissions')}
								</div>

								<div class="flex items-center gap-2 min-w-0">
									<div class="text-xs text-base-500 truncate">
										{$i18n.t(
											toolApprovalModes.find((mode) => mode.value === toolApprovalMode)?.label ??
												'Full access'
										)}
									</div>
									<div class="text-base-500">
										<ChevronRight />
									</div>
								</div>
							</div>
						</button>

						<div class="h-px mx-1 my-1 bg-base-100 dark:bg-base-800"></div>
					{/if}
				</div>
			{/if}

			{#if tab === ''}
				<div in:fly={{ x: -20, duration: 150 }}>
					<Tooltip
						content={fileUploadCapableModels.length !== selectedModels.length
							? $i18n.t('Model(s) do not support file upload')
							: !fileUploadEnabled
								? $i18n.t('You do not have permission to upload files.')
								: ''}
						className="w-full"
					>
						<button
							role="menuitem"
							class="flex w-full gap-2 items-center h-[1.6875rem] px-2 text-[0.8125rem] font-normal select-none cursor-pointer hover:bg-base-50/40 dark:hover:bg-base-800/40 rounded-xl text-start {!fileUploadEnabled
								? 'opacity-50'
								: ''}"
							type="button"
							on:click={() => {
								if (fileUploadEnabled) {
									uploadFilesHandler();
									show = false;
								}
							}}
						>
							<Clip />

							<div class="line-clamp-1">{$i18n.t('Upload Files')}</div>
						</button>
					</Tooltip>

					{#if showCapture}
						<button
							role="menuitem"
							type="button"
							class="flex w-full gap-2 items-center h-[1.6875rem] px-2 text-[0.8125rem] font-normal cursor-pointer hover:bg-base-50/40 dark:hover:bg-base-800/40 rounded-xl text-start"
							on:click={() => {
								tab = 'capture';
							}}
						>
							<Viewfinder />
							<div class="flex items-center w-full justify-between">
								<div>{$i18n.t('Capture')}</div>
								<div class="text-base-500"><ChevronRight /></div>
							</div>
						</button>
					{/if}

					{#if showAddContext}
						<button
							role="menuitem"
							type="button"
							class="flex w-full gap-2 items-center h-[1.6875rem] px-2 text-[0.8125rem] font-normal cursor-pointer hover:bg-base-50/40 dark:hover:bg-base-800/40 rounded-xl text-start"
							on:click={() => {
								tab = 'attachments';
							}}
						>
							<DocumentDuplicate />
							<div class="flex items-center w-full justify-between">
								<div>{$i18n.t('Attachments')}</div>
								<div class="text-base-500"><ChevronRight /></div>
							</div>
						</button>
					{/if}
				</div>
			{:else if tab === 'capture' && showCapture}
				<div in:fly={{ x: 20, duration: 150 }}>
					<button
						role="menuitem"
						type="button"
						class="flex w-full gap-2 items-center h-[1.6875rem] px-2 text-[0.8125rem] font-normal cursor-pointer hover:bg-base-50/40 dark:hover:bg-base-800/40 rounded-xl text-start"
						on:click={() => {
							tab = '';
						}}
					>
						<ChevronLeft />
						<div>{$i18n.t('Capture')}</div>
					</button>

					{#if recordActions}
						<!-- i18n:parse cannot see keys passed in as variables, so these keep them in the locale files: $i18n.t('Record') $i18n.t('Capture Audio') -->
						<!-- Earlier wording, kept so i18n:parse does not drop its translations: $i18n.t('Upload Audio') -->
						{#each [{ label: 'Record', icon: Mic, action: recordActions.record }, { label: 'Capture Audio', icon: CursorArrowRays, action: recordActions.captureAudio }] as item}
							<button
								role="menuitem"
								type="button"
								class="flex w-full gap-2 items-center h-[1.6875rem] px-2 text-[0.8125rem] font-normal cursor-pointer hover:bg-base-50/40 dark:hover:bg-base-800/40 rounded-xl text-start"
								on:click={() => {
									show = false;
									item.action();
								}}
							>
								<svelte:component this={item.icon} className="size-4" />
								<div class="line-clamp-1">{$i18n.t(item.label)}</div>
							</button>
						{/each}
					{/if}

					{#if showImageCapture}
						<Tooltip
							content={fileUploadCapableModels.length !== selectedModels.length
								? $i18n.t('Model(s) do not support file upload')
								: !fileUploadEnabled
									? $i18n.t('You do not have permission to upload files.')
									: ''}
							className="w-full"
						>
							<button
								role="menuitem"
								class="flex w-full gap-2 items-center h-[1.6875rem] px-2 text-[0.8125rem] font-normal select-none cursor-pointer hover:bg-base-50/40 dark:hover:bg-base-800/40 rounded-xl text-start {!fileUploadEnabled
									? 'opacity-50'
									: ''}"
								type="button"
								on:click={() => {
									if (fileUploadEnabled) {
										if (!detectMobile()) {
											screenCaptureHandler();
										} else {
											const cameraInputElement = document.getElementById('camera-input');

											if (cameraInputElement) {
												cameraInputElement.click();
											}
										}
										show = false;
									}
								}}
							>
								<Camera className="size-4" />
								<div class="line-clamp-1">
									{detectMobile() ? $i18n.t('Camera') : $i18n.t('Screenshot')}
								</div>
							</button>
						</Tooltip>
					{/if}
				</div>
			{:else if tab === 'attachments'}
				<div in:fly={{ x: 20, duration: 150 }}>
					<button
						role="menuitem"
						type="button"
						class="flex w-full gap-2 items-center h-[1.6875rem] px-2 text-[0.8125rem] font-normal cursor-pointer hover:bg-base-50/40 dark:hover:bg-base-800/40 rounded-xl text-start"
						on:click={() => {
							tab = '';
						}}
					>
						<ChevronLeft />
						<div>{$i18n.t('Attachments')}</div>
					</button>

					{#if $visibleControls['chat.attach_webpage']}
						<Tooltip
							content={!webUploadEnabled
								? $i18n.t('You do not have permission to upload web content.')
								: ''}
							className="w-full"
						>
							<button
								role="menuitem"
								class="flex w-full gap-2 items-center h-[1.6875rem] px-2 text-[0.8125rem] font-normal select-none cursor-pointer hover:bg-base-50/40 dark:hover:bg-base-800/40 rounded-xl text-start {!webUploadEnabled
									? 'opacity-50'
									: ''}"
								type="button"
								on:click={() => {
									if (webUploadEnabled) {
										showAttachWebpageModal = true;
										show = false;
									}
								}}
							>
								<GlobeAlt />
								<div class="line-clamp-1">{$i18n.t('Attach Webpage')}</div>
							</button>
						</Tooltip>
					{/if}

					{#if ($canUseNotes || $canUseCanvas || $canUseArtifacts) && $visibleControls['chat.attach_notes']}
						<Tooltip
							content={fileUploadCapableModels.length !== selectedModels.length
								? $i18n.t('Model(s) do not support file upload')
								: !fileUploadEnabled
									? $i18n.t('You do not have permission to upload files.')
									: ''}
							className="w-full"
						>
							<button
								role="menuitem"
								class="flex gap-2 w-full items-center h-[1.6875rem] px-2 text-[0.8125rem] font-normal select-none cursor-pointer hover:bg-base-50/40 dark:hover:bg-base-800/40 rounded-xl text-start {!fileUploadEnabled
									? 'opacity-50'
									: ''}"
								on:click={() => {
									if (fileUploadEnabled) {
										tab = 'library';
									}
								}}
							>
								<NotesIcon className="size-3.5" />

								<div class="flex items-center w-full justify-between">
									<div class=" line-clamp-1">
										{$i18n.t('Attach from Library')}
									</div>

									<div class="text-base-500">
										<ChevronRight />
									</div>
								</div>
							</button>
						</Tooltip>
					{/if}

					{#if $visibleControls['chat.attach_files']}
						<Tooltip
							content={fileUploadCapableModels.length !== selectedModels.length
								? $i18n.t('Model(s) do not support file upload')
								: !fileUploadEnabled
									? $i18n.t('You do not have permission to upload files.')
									: ''}
							className="w-full"
						>
							<button
								role="menuitem"
								class="flex gap-2 w-full items-center h-[1.6875rem] px-2 text-[0.8125rem] font-normal select-none cursor-pointer hover:bg-base-50/40 dark:hover:bg-base-800/40 rounded-xl text-start {!fileUploadEnabled
									? 'opacity-50'
									: ''}"
								on:click={() => {
									if (fileUploadEnabled) {
										tab = 'files';
									}
								}}
							>
								<DocumentArrowUp />

								<div class="flex items-center w-full justify-between">
									<div class="line-clamp-1">
										{$i18n.t('Attach Files')}
									</div>

									<div class="text-base-500">
										<ChevronRight />
									</div>
								</div>
							</button>
						</Tooltip>
					{/if}

					{#if $visibleControls['chat.attach_knowledge']}
						<Tooltip
							content={fileUploadCapableModels.length !== selectedModels.length
								? $i18n.t('Model(s) do not support file upload')
								: !fileUploadEnabled
									? $i18n.t('You do not have permission to upload files.')
									: ''}
							className="w-full"
						>
							<button
								role="menuitem"
								class="flex gap-2 w-full items-center h-[1.6875rem] px-2 text-[0.8125rem] font-normal cursor-pointer hover:bg-base-50/40 dark:hover:bg-base-800/40 rounded-xl text-start {!fileUploadEnabled
									? 'opacity-50'
									: ''}"
								on:click={() => {
									if (fileUploadEnabled) {
										tab = 'knowledge';
									}
								}}
							>
								<Database />

								<div class="flex items-center w-full justify-between">
									<div class=" line-clamp-1">
										{$i18n.t('Attach Knowledge')}
									</div>

									<div class="text-base-500">
										<ChevronRight />
									</div>
								</div>
							</button>
						</Tooltip>
					{/if}

					{#if $visibleControls['chat.reference_chats']}
						<Tooltip
							content={fileUploadCapableModels.length !== selectedModels.length
								? $i18n.t('Model(s) do not support file upload')
								: !fileUploadEnabled
									? $i18n.t('You do not have permission to upload files.')
									: ''}
							className="w-full"
						>
							<button
								role="menuitem"
								class="flex gap-2 w-full items-center h-[1.6875rem] px-2 text-[0.8125rem] font-normal cursor-pointer hover:bg-base-50/40 dark:hover:bg-base-800/40 rounded-xl text-start {!fileUploadEnabled
									? 'opacity-50'
									: ''}"
								on:click={() => {
									if (fileUploadEnabled) {
										tab = 'chats';
									}
								}}
							>
								<ClockRotateRight />

								<div class="flex items-center w-full justify-between">
									<div class=" line-clamp-1">
										{$i18n.t('Reference Chats')}
									</div>

									<div class="text-base-500">
										<ChevronRight />
									</div>
								</div>
							</button>
						</Tooltip>
					{/if}

					{#if fileUploadEnabled}
						{#if $config?.features?.enable_google_drive_integration}
							<button
								role="menuitem"
								class="flex w-full gap-2 items-center h-[1.6875rem] px-2 text-[0.8125rem] font-normal select-none cursor-pointer hover:bg-base-50/40 dark:hover:bg-base-800/40 rounded-xl text-start"
								type="button"
								on:click={() => {
									uploadGoogleDriveHandler();
									show = false;
								}}
							>
								<svg
									xmlns="http://www.w3.org/2000/svg"
									viewBox="0 0 87.3 78"
									class="size-3.5 shrink-0"
								>
									<path
										d="m6.6 66.85 3.85 6.65c.8 1.4 1.95 2.5 3.3 3.3l13.75-23.8h-27.5c0 1.55.4 3.1 1.2 4.5z"
										fill="#0066da"
									/>
									<path
										d="m43.65 25-13.75-23.8c-1.35.8-2.5 1.9-3.3 3.3l-25.4 44a9.06 9.06 0 0 0 -1.2 4.5h27.5z"
										fill="#00ac47"
									/>
									<path
										d="m73.55 76.8c1.35-.8 2.5-1.9 3.3-3.3l1.6-2.75 7.65-13.25c.8-1.4 1.2-2.95 1.2-4.5h-27.502l5.852 11.5z"
										fill="#ea4335"
									/>
									<path
										d="m43.65 25 13.75-23.8c-1.35-.8-2.9-1.2-4.5-1.2h-18.5c-1.6 0-3.15.45-4.5 1.2z"
										fill="#00832d"
									/>
									<path
										d="m59.8 53h-32.3l-13.75 23.8c1.35.8 2.9 1.2 4.5 1.2h50.8c1.6 0 3.15-.45 4.5-1.2z"
										fill="#2684fc"
									/>
									<path
										d="m73.4 26.5-12.7-22c-.8-1.4-1.95-2.5-3.3-3.3l-13.75 23.8 16.15 28h27.45c0-1.55-.4-3.1-1.2-4.5z"
										fill="#ffba00"
									/>
								</svg>
								<div class="line-clamp-1">{$i18n.t('Google Drive')}</div>
							</button>
						{/if}

						{#if $config?.features?.enable_onedrive_integration && ($config?.features?.enable_onedrive_personal || $config?.features?.enable_onedrive_business)}
							<button
								role="menuitem"
								class="flex gap-2 w-full items-center h-[1.6875rem] px-2 text-[0.8125rem] font-normal select-none cursor-pointer hover:bg-base-50/40 dark:hover:bg-base-800/40 rounded-xl text-start {!fileUploadEnabled
									? 'opacity-50'
									: ''}"
								on:click={() => {
									tab = 'microsoft_onedrive';
								}}
							>
								<svg
									xmlns="http://www.w3.org/2000/svg"
									viewBox="0 0 32 32"
									class="size-3.5"
									fill="none"
								>
									<mask
										id="mask0_87_7796"
										style="mask-type:alpha"
										maskUnits="userSpaceOnUse"
										x="0"
										y="6"
										width="32"
										height="20"
									>
										<path
											d="M7.82979 26C3.50549 26 0 22.5675 0 18.3333C0 14.1921 3.35322 10.8179 7.54613 10.6716C9.27535 7.87166 12.4144 6 16 6C20.6308 6 24.5169 9.12183 25.5829 13.3335C29.1316 13.3603 32 16.1855 32 19.6667C32 23.0527 29 26 25.8723 25.9914L7.82979 26Z"
											fill="#C4C4C4"
										/>
									</mask>
									<g mask="url(#mask0_87_7796)">
										<path
											d="M7.83017 26.0001C5.37824 26.0001 3.18957 24.8966 1.75391 23.1691L18.0429 16.3335L30.7089 23.4647C29.5926 24.9211 27.9066 26.0001 26.0004 25.9915C23.1254 26.0001 12.0629 26.0001 7.83017 26.0001Z"
											fill="url(#paint0_linear_87_7796)"
										/>
										<path
											d="M25.5785 13.3149L18.043 16.3334L30.709 23.4647C31.5199 22.4065 32.0004 21.0916 32.0004 19.6669C32.0004 16.1857 29.1321 13.3605 25.5833 13.3337C25.5817 13.3274 25.5801 13.3212 25.5785 13.3149Z"
											fill="url(#paint1_linear_87_7796)"
										/>
										<path
											d="M7.06445 10.7028L18.0423 16.3333L25.5779 13.3148C24.5051 9.11261 20.6237 6 15.9997 6C12.4141 6 9.27508 7.87166 7.54586 10.6716C7.3841 10.6773 7.22358 10.6877 7.06445 10.7028Z"
											fill="url(#paint2_linear_87_7796)"
										/>
										<path
											d="M1.7535 23.1687L18.0425 16.3331L7.06471 10.7026C3.09947 11.0792 0 14.3517 0 18.3331C0 20.1665 0.657197 21.8495 1.7535 23.1687Z"
											fill="url(#paint3_linear_87_7796)"
										/>
									</g>
									<defs>
										<linearGradient
											id="paint0_linear_87_7796"
											x1="4.42591"
											y1="24.6668"
											x2="27.2309"
											y2="23.2764"
											gradientUnits="userSpaceOnUse"
										>
											<stop stop-color="#2086B8" />
											<stop offset="1" stop-color="#46D3F6" />
										</linearGradient>
										<linearGradient
											id="paint1_linear_87_7796"
											x1="23.8302"
											y1="19.6668"
											x2="30.2108"
											y2="15.2082"
											gradientUnits="userSpaceOnUse"
										>
											<stop stop-color="#1694DB" />
											<stop offset="1" stop-color="#62C3FE" />
										</linearGradient>
										<linearGradient
											id="paint2_linear_87_7796"
											x1="8.51037"
											y1="7.33333"
											x2="23.3335"
											y2="15.9348"
											gradientUnits="userSpaceOnUse"
										>
											<stop stop-color="#0D3D78" />
											<stop offset="1" stop-color="#063B83" />
										</linearGradient>
										<linearGradient
											id="paint3_linear_87_7796"
											x1="-0.340429"
											y1="19.9998"
											x2="14.5634"
											y2="14.4649"
											gradientUnits="userSpaceOnUse"
										>
											<stop stop-color="#16589B" />
											<stop offset="1" stop-color="#1464B7" />
										</linearGradient>
									</defs>
								</svg>

								<div class="flex items-center w-full justify-between">
									<div class=" line-clamp-1">
										{$i18n.t('Microsoft OneDrive')}
									</div>

									<div class="text-base-500">
										<ChevronRight />
									</div>
								</div>
							</button>
						{/if}
					{/if}
				</div>
			{:else if tab === 'tool_permissions'}
				<div class="flex min-h-0 flex-col overflow-hidden" in:fly={{ x: 20, duration: 150 }}>
					<button
						role="menuitem"
						class="flex w-full shrink-0 justify-between gap-2 items-center h-[1.6875rem] px-2 text-[0.8125rem] font-normal select-none cursor-pointer rounded-xl hover:bg-base-50/40 dark:hover:bg-base-800/40"
						on:click={() => {
							tab = '';
						}}
					>
						<ChevronLeft />

						<div class="flex items-center w-full justify-between">
							<div>
								{$i18n.t('Tool Permissions')}
							</div>
						</div>
					</button>

					<div class="mt-1 space-y-1">
						{#each toolApprovalModes as mode}
							<Tooltip content={$i18n.t(mode.description)} className="w-full">
								<button
									role="menuitemradio"
									aria-checked={toolApprovalMode === mode.value}
									class="flex gap-2 w-full items-center h-[1.6875rem] px-2 text-[0.8125rem] font-normal cursor-pointer hover:bg-base-50/40 dark:hover:bg-base-800/40 rounded-xl text-start"
									on:click={() => {
										toolApprovalMode = mode.value;
										onToolApprovalModeChange(mode.value);
										tab = '';
									}}
								>
									<div class="flex items-center w-full justify-between min-w-0">
										<div class="line-clamp-1">{$i18n.t(mode.label)}</div>
										{#if toolApprovalMode === mode.value}
											<svg
												class="size-3 shrink-0 text-base-500"
												viewBox="0 0 24 24"
												fill="none"
												stroke="currentColor"
												stroke-width="2.5"
												stroke-linecap="round"
												stroke-linejoin="round"
											>
												<polyline points="20 6 9 17 4 12" />
											</svg>
										{/if}
									</div>
								</button>
							</Tooltip>
						{/each}
					</div>
				</div>
			{:else if tab === 'knowledge'}
				<div class="flex min-h-0 flex-col overflow-hidden" in:fly={{ x: 20, duration: 150 }}>
					<div role="menu" class="shrink-0">
						<button
							role="menuitem"
							class="flex w-full shrink-0 justify-between gap-2 items-center h-[1.6875rem] px-2 text-[0.8125rem] font-normal select-none cursor-pointer rounded-xl hover:bg-base-50/40 dark:hover:bg-base-800/40"
							on:click={() => {
								tab = 'attachments';
							}}
						>
							<ChevronLeft />

							<div class="flex items-center w-full justify-between">
								<div>
									{$i18n.t('Knowledge')}
								</div>
							</div>
						</button>
					</div>

					<Knowledge {onSelect} />
				</div>
			{:else if tab === 'library'}
				<div class="flex min-h-0 flex-col overflow-hidden" in:fly={{ x: 20, duration: 150 }}>
					<div role="menu" class="shrink-0">
						<button
							role="menuitem"
							class="flex w-full shrink-0 justify-between gap-2 items-center h-[1.6875rem] px-2 text-[0.8125rem] font-normal select-none cursor-pointer rounded-xl hover:bg-base-50/40 dark:hover:bg-base-800/40"
							on:click={() => {
								tab = 'attachments';
							}}
						>
							<ChevronLeft />

							<div class="flex items-center w-full justify-between">
								<div>
									{$i18n.t('Library')}
								</div>
							</div>
						</button>
					</div>

					<Library {onSelect} />
				</div>
			{:else if tab === 'files'}
				<div class="flex min-h-0 flex-col overflow-hidden" in:fly={{ x: 20, duration: 150 }}>
					<div role="menu" class="shrink-0">
						<button
							role="menuitem"
							class="flex w-full shrink-0 justify-between gap-2 items-center h-[1.6875rem] px-2 text-[0.8125rem] font-normal select-none cursor-pointer rounded-xl hover:bg-base-50/40 dark:hover:bg-base-800/40"
							on:click={() => {
								tab = 'attachments';
							}}
						>
							<ChevronLeft />

							<div class="flex items-center w-full justify-between">
								<div>
									{$i18n.t('Files')}
								</div>
							</div>
						</button>
					</div>

					<Files {onSelect} />
				</div>
			{:else if tab === 'chats'}
				<div class="flex min-h-0 flex-col overflow-hidden" in:fly={{ x: 20, duration: 150 }}>
					<div role="menu" class="shrink-0">
						<button
							role="menuitem"
							class="flex w-full shrink-0 justify-between gap-2 items-center h-[1.6875rem] px-2 text-[0.8125rem] font-normal select-none cursor-pointer rounded-xl hover:bg-base-50/40 dark:hover:bg-base-800/40"
							on:click={() => {
								tab = 'attachments';
							}}
						>
							<ChevronLeft />

							<div class="flex items-center w-full justify-between">
								<div>
									{$i18n.t('Chats')}
								</div>
							</div>
						</button>
					</div>

					<Chats {chatId} {onSelect} />
				</div>
			{:else if tab === 'microsoft_onedrive'}
				<div in:fly={{ x: 20, duration: 150 }}>
					<button
						role="menuitem"
						class="flex w-full justify-between gap-2 items-center h-[1.6875rem] px-2 text-[0.8125rem] font-normal select-none cursor-pointer rounded-xl hover:bg-base-50/40 dark:hover:bg-base-800/40"
						on:click={() => {
							tab = 'attachments';
						}}
					>
						<ChevronLeft />

						<div class="flex items-center w-full justify-between">
							<div>
								{$i18n.t('Microsoft OneDrive')}
							</div>
						</div>
					</button>

					{#if $config?.features?.enable_onedrive_personal}
						<button
							role="menuitem"
							class="flex w-full gap-2 items-center h-[1.6875rem] px-2 text-[0.8125rem] font-normal select-none cursor-pointer hover:bg-base-50/40 dark:hover:bg-base-800/40 rounded-xl text-start"
							type="button"
							on:click={() => {
								uploadOneDriveHandler('personal');
								show = false;
							}}
						>
							<div class="flex flex-col">
								<div class="line-clamp-1">{$i18n.t('Microsoft OneDrive (personal)')}</div>
							</div>
						</button>
					{/if}

					{#if $config?.features?.enable_onedrive_business}
						<button
							role="menuitem"
							class="flex w-full gap-2 items-center h-[1.6875rem] px-2 text-[0.8125rem] font-normal select-none cursor-pointer hover:bg-base-50/40 dark:hover:bg-base-800/40 rounded-xl text-start"
							type="button"
							on:click={() => {
								uploadOneDriveHandler('organizations');
								show = false;
							}}
						>
							<div class="line-clamp-1">
								{$i18n.t('Microsoft OneDrive (work/school)')}
							</div>
						</button>
					{/if}
				</div>
			{/if}
			<slot name="terminal" />
			<slot name="integrations" />
		</DropdownMenu>
	</div>
</Dropdown>
