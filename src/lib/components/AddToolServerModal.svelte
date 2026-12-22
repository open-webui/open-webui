<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import { v4 as uuidv4 } from 'uuid';

	import fileSaver from 'file-saver';
	const { saveAs } = fileSaver;

	import { toast } from 'svelte-sonner';
	import { getContext, tick } from 'svelte';
	const i18n = getContext<any>('i18n');

	import Modal from '$lib/components/common/Modal.svelte';
	import Plus from '$lib/components/icons/Plus.svelte';
	import Minus from '$lib/components/icons/Minus.svelte';
	import PencilSolid from '$lib/components/icons/PencilSolid.svelte';
	import SensitiveInput from '$lib/components/common/SensitiveInput.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import Switch from '$lib/components/common/Switch.svelte';
	import Tags from './common/Tags.svelte';
	import { compressImage, slugify } from '$lib/utils';
	import { uploadFile } from '$lib/apis/files';
	import { WEBUI_BASE_URL } from '$lib/constants';
	import {
		verifyToolServerConnection,
		registerOAuthClient,
		initiateOAuthRedirect
	} from '$lib/apis/configs';
	import { settings } from '$lib/stores';
	import AccessControlModal from '$lib/components/workspace/common/AccessControlModal.svelte';
	import AccessButton from '$lib/components/common/AccessButton.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import XMark from '$lib/components/icons/XMark.svelte';
	import Textarea from './common/Textarea.svelte';
	import ConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';

	export let onSubmit: Function = () => {};
	export let onDelete: Function = () => {};

	export let show = false;
	export let edit = false;

	export let connection: any = null;
	export let openapi = false;

	let inputElement = null;

	// Earlier wording, kept so i18n:parse does not drop its translations:
	// $i18n.t('MCP support is experimental and its specification changes often, which can lead to incompatibilities. OpenAPI specification support is directly maintained by the Open WebUI team, making it the more reliable option for compatibility.')
	// $i18n.t('Read more →')
	let type = 'mcp'; // 'openapi', 'mcp'

	let url = '';

	let spec_type = 'url'; // 'url', 'json'
	let spec = ''; // used when spec_type is 'json'
	let path = 'openapi.json';

	let auth_type = 'bearer';
	let forwardCookies = false;
	let key = '';
	let headers = '';

	let functionNameFilterList = '';
	let accessGrants = [];

	let id = '';
	let name = '';
	let description = '';

	// The connector's image, shown in connector lists and the chat tool picker.
	let profileImageUrl = '';
	let profileImageInput: HTMLInputElement;
	let profileImageButton: HTMLButtonElement;
	const profileImageTypes = ['image/png', 'image/jpeg', 'image/webp', 'image/gif'];
	// Stored as a link to the uploaded file, like model profile images.
	$: profileImageSrc = profileImageUrl
		? profileImageUrl.startsWith('/')
			? `${WEBUI_BASE_URL}${profileImageUrl}`
			: profileImageUrl
		: `${WEBUI_BASE_URL}/static/favicon.png`;

	const profileImageHandler = async (event: Event) => {
		const input = event.currentTarget as HTMLInputElement;
		const file = input.files?.[0];
		input.value = '';
		if (!file || !profileImageTypes.includes(file.type)) return;

		const dataUrl = await new Promise<string>((resolve, reject) => {
			const reader = new FileReader();
			reader.onload = () => resolve(`${reader.result}`);
			reader.onerror = reject;
			reader.readAsDataURL(file);
		});
		// Resizing would drop GIF animation, so GIFs are kept as they are.
		profileImageUrl =
			file.type === 'image/gif' ? dataUrl : `${await compressImage(dataUrl, 250, 250)}`;
	};

	let oauthClientInfo = null;

	let oauthClientId = '';
	let oauthClientSecret = '';
	let oauthServerUrl = '';
	let oauthScope = '';
	let oauthResourceParameter = 'auto';

	let enable = true;
	let loading = false;
	let showAdvanced = false;
	let showAccessControlModal = false;
	let showDeleteConfirmDialog = false;

	const inputClass =
		'bg-transparent outline-hidden placeholder:text-base-300 dark:placeholder:text-base-700';
	const selectClass =
		'bg-transparent pe-5 outline-hidden placeholder:text-base-300 dark:placeholder:text-base-700';
	const oauthAuthTypes = ['oauth_2.1', 'oauth_2.1_static', 'oauth_2.1_cimd'];
	$: verifyLabel = oauthAuthTypes.includes(auth_type)
		? $i18n.t('Check OAuth Discovery')
		: $i18n.t('Verify Connection');
	const verifySuccessMessage = () =>
		oauthAuthTypes.includes(auth_type)
			? $i18n.t('OAuth discovery successful')
			: $i18n.t('Connection successful');

	const ensureConnectionId = () => {
		if (type === 'mcp' && !edit && !id.trim()) {
			id = slugify(name.trim()) || uuidv4();
		}
	};

	const authorizeOAuthHandler = () => {
		if (!id) {
			toast.error($i18n.t('Please enter a Connection ID before authorizing OAuth.'));
			return;
		}

		if (!edit) {
			toast.error($i18n.t('Please save the connection before authorizing OAuth'));
			return;
		}

		initiateOAuthRedirect({
			id: `server:mcp:${id}`,
			serverId: id,
			authType: 'mcp'
		});
	};

	const registerOAuthClientHandler = async () => {
		if (url === '') {
			toast.error($i18n.t('Please enter a valid URL'));
			return;
		}

		if (auth_type === 'oauth_2.1_static' && (!oauthClientId || !oauthClientSecret)) {
			toast.error($i18n.t('Please enter Client ID and Client Secret'));
			return;
		}

		ensureConnectionId();
		if (!id.trim()) {
			toast.error($i18n.t('Enter a Connection ID to register.'));
			return;
		}

		// client_id is the tool server ID (used as the internal lookup key for both flows).
		// For static, client_secret signals the backend to use the static credential path.
		// The actual OAuth client_id/secret come from the connection info at save time.
		const formData: {
			url: string;
			client_id: string;
			client_secret?: string;
			oauth_server_url?: string;
			oauth_scope?: string;
			auth_type?: string;
		} = {
			url: url,
			client_id: id,
			auth_type,
			...(oauthScope ? { oauth_scope: oauthScope } : {}),
			...(auth_type === 'oauth_2.1_static'
				? { client_secret: oauthClientSecret, oauth_server_url: oauthServerUrl }
				: {})
		};

		const res = await registerOAuthClient(getAccessToken(), formData, 'mcp').catch((err) => {
			// Some servers advertise registration but only accept their partners (Dropbox, Figma).
			if (auth_type === 'oauth_2.1') {
				auth_type = 'oauth_2.1_static';
				toast.error(
					$i18n.t(
						"This server doesn't allow automatic registration. Enter your own Client ID and Client Secret."
					)
				);
			} else if (auth_type === 'oauth_2.1_cimd') {
				toast.error(`${err}`);
			} else {
				toast.error($i18n.t('Registration failed'));
			}
			return null;
		});

		if (res) {
			// $i18n.t('Please save the connection to persist the OAuth client information and do not change the ID');
			toast.warning(
				$i18n.t('Save the connection to keep the OAuth details. Keep the Connection ID unchanged.')
			);
			toast.success($i18n.t('Registration successful'));

			console.debug('Registration successful', res);
			oauthClientInfo = res?.oauth_client_info ?? null;
		}
	};

	const verifyHandler = async () => {
		if (url === '') {
			toast.error($i18n.t('Please enter a valid URL'));
			return;
		}

		if (['openapi', ''].includes(type)) {
			if (spec_type === 'json' && spec === '') {
				toast.error($i18n.t('Please enter a valid JSON spec'));
				return;
			}

			if (spec_type === 'url' && path === '') {
				toast.error($i18n.t('Please enter a valid path'));
				return;
			}
		}

		if (headers) {
			try {
				let _headers = JSON.parse(headers);
				if (typeof _headers !== 'object' || Array.isArray(_headers)) {
					_headers = null;
					throw new Error('Headers must be a valid JSON object');
				}
				headers = JSON.stringify(_headers, null, 2);
			} catch (error) {
				toast.error($i18n.t('Headers must be a valid JSON object'));
				return;
			}
		}

		const res = await verifyToolServerConnection(getAccessToken(), {
			url,
			path,
			type,
			auth_type,
			headers: headers ? JSON.parse(headers) : undefined,
			key,
			config: {
				enable: enable,
				access_grants: accessGrants
			},
			info: {
				id,
				name,
				description,
				...(profileImageUrl ? { profile_image_url: profileImageUrl } : {}),
				...(oauthAuthTypes.includes(auth_type)
					? {
							...(oauthServerUrl ? { oauth_server_url: oauthServerUrl } : {}),
							...(oauthScope ? { oauth_scope: oauthScope } : {}),
							oauth_resource_parameter: oauthResourceParameter
						}
					: {})
			}
		}).catch((err) => {
			toast.error($i18n.t('Connection failed'));
		});

		if (res) {
			toast.success(verifySuccessMessage());
			console.debug('Connection successful', res);
		}
	};

	const importHandler = async (e) => {
		const file = e.target.files[0];
		if (!file) return;

		const reader = new FileReader();
		reader.onload = async (event) => {
			const json = event.target.result;
			console.log('importHandler', json);

			try {
				let data = JSON.parse(json);
				// validate data
				if (Array.isArray(data)) {
					if (data.length === 0) {
						toast.error($i18n.t('Please select a valid JSON file'));
						return;
					}
					data = data[0];
				}

				if (data.type) type = data.type;
				if (data.url) url = data.url;

				if (data.spec_type) spec_type = data.spec_type;
				if (data.spec) spec = data.spec;
				if (data.path) path = data.path;

				if (data.auth_type) auth_type = data.auth_type;
				forwardCookies = data.forward_cookies ?? false;
				if (data.headers) headers = JSON.stringify(data.headers, null, 2);
				if (data.key) key = data.key;

				if (data.info) {
					id = data.info.id ?? '';
					name = data.info.name ?? '';
					description = data.info.description ?? '';
					profileImageUrl = data.info.profile_image_url ?? '';
					oauthScope = data.info.oauth_scope ?? '';
					oauthResourceParameter = data.info.oauth_resource_parameter ?? 'auto';
				}

				if (data.config) {
					enable = data.config.enable ?? true;
					accessGrants = data.config.access_grants ?? [];
				}

				if (data.info?.id) {
					await tick();
					id = data.info.id;
				}

				toast.success($i18n.t('Import successful'));
			} catch (error) {
				toast.error($i18n.t('Please select a valid JSON file'));
			}
		};
		reader.readAsText(file);
	};

	const exportHandler = async () => {
		// export current connection as json file
		const json = JSON.stringify([
			{
				type,
				url,

				spec_type,
				spec,
				path,

				auth_type,
				...(['', 'openapi'].includes(type) ? { forward_cookies: forwardCookies } : {}),
				headers: headers ? JSON.parse(headers) : undefined,
				key,

				info: {
					id: id,
					name: name,
					description: description,
					...(profileImageUrl ? { profile_image_url: profileImageUrl } : {}),
					...(type === 'mcp' && oauthAuthTypes.includes(auth_type)
						? {
								...(oauthScope ? { oauth_scope: oauthScope } : {}),
								oauth_resource_parameter: oauthResourceParameter
							}
						: {})
				}
			}
		]);

		const blob = new Blob([json], {
			type: 'application/json'
		});

		saveAs(blob, `tool-server-${id || name || 'export'}.json`);
	};

	const submitHandler = async () => {
		loading = true;
		ensureConnectionId();

		// remove trailing slash from url for non-MCP connections
		// MCP servers may require a trailing slash; stripping it can cause
		// 301 redirects that lose auth headers (see #21179)
		if (type !== 'mcp') {
			url = url.replace(/\/$/, '');
		}
		if (id.includes(':') || id.includes('|')) {
			toast.error(
				type === 'mcp'
					? $i18n.t('Connection ID cannot contain ":" or "|" characters')
					: $i18n.t('ID cannot contain ":" or "|" characters')
			);
			loading = false;
			return;
		}

		if (type === 'mcp' && oauthAuthTypes.includes(auth_type) && !oauthClientInfo) {
			toast.error($i18n.t('Please register the OAuth client'));
			loading = false;
			return;
		}

		// validate spec
		if (spec_type === 'json') {
			try {
				const specJSON = JSON.parse(spec);
				spec = JSON.stringify(specJSON, null, 2);
			} catch (e) {
				toast.error($i18n.t('Please enter a valid JSON spec'));
				loading = false;
				return;
			}
		}

		if (headers) {
			try {
				const _headers = JSON.parse(headers);
				if (typeof _headers !== 'object' || Array.isArray(_headers)) {
					throw new Error('Headers must be a valid JSON object');
				}
				headers = JSON.stringify(_headers, null, 2);
			} catch (error) {
				toast.error($i18n.t('Headers must be a valid JSON object'));
				loading = false;
				return;
			}
		}

		if (profileImageUrl.startsWith('data:')) {
			const blob = await (await fetch(profileImageUrl)).blob();
			const uploaded = await uploadFile(
				getAccessToken(),
				new File([blob], `profile.${blob.type.split('/')[1].split('+')[0]}`, { type: blob.type }),
				null,
				false,
				false
			).catch((error) => {
				toast.error(`${error}`);
				return null;
			});
			if (!uploaded?.id) {
				loading = false;
				return;
			}
			profileImageUrl = `/api/v1/files/${uploaded.id}/content`;
		}

		const connection = {
			type,
			url,

			spec_type,
			spec,
			path,

			auth_type,
			...(['', 'openapi'].includes(type) ? { forward_cookies: forwardCookies } : {}),
			headers: headers ? JSON.parse(headers) : undefined,

			key,
			config: {
				enable: enable,
				function_name_filter_list: functionNameFilterList,
				access_grants: accessGrants
			},
			info: {
				id: id,
				name: name,
				description: description,
				...(profileImageUrl ? { profile_image_url: profileImageUrl } : {}),
				...(type === 'mcp' && oauthAuthTypes.includes(auth_type)
					? {
							...(oauthScope ? { oauth_scope: oauthScope } : {}),
							oauth_resource_parameter: oauthResourceParameter
						}
					: {}),
				...(oauthClientInfo ? { oauth_client_info: oauthClientInfo } : {}),
				...(auth_type === 'oauth_2.1_static'
					? {
							oauth_client_id: oauthClientId,
							oauth_client_secret: oauthClientSecret,
							oauth_server_url: oauthServerUrl
						}
					: {})
			}
		};

		await onSubmit(connection);

		loading = false;
		show = false;

		// reset form
		type = 'mcp';
		url = '';

		spec_type = 'url';
		spec = '';
		path = 'openapi.json';

		key = '';
		auth_type = 'bearer';
		forwardCookies = false;

		id = '';
		name = '';
		description = '';
		profileImageUrl = '';

		oauthClientInfo = null;
		oauthClientId = '';
		oauthClientSecret = '';
		oauthServerUrl = '';
		oauthScope = '';
		oauthResourceParameter = 'auto';

		enable = true;
		functionNameFilterList = '';
		accessGrants = [];
		headers = '';
		showAdvanced = false;
	};

	const init = async () => {
		if (!connection) type = openapi ? 'openapi' : 'mcp';
		forwardCookies = connection?.forward_cookies ?? false;
		if (connection) {
			type = connection?.type ?? 'openapi';
			url = connection.url;

			spec_type = connection?.spec_type ?? 'url';
			spec = connection?.spec ?? '';
			path = connection?.path ?? 'openapi.json';

			auth_type = connection?.auth_type ?? 'bearer';
			headers = connection?.headers ? JSON.stringify(connection.headers, null, 2) : '';

			key = connection?.key ?? '';

			id = connection.info?.id ?? '';
			name = connection.info?.name ?? '';
			description = connection.info?.description ?? '';
			profileImageUrl = connection.info?.profile_image_url ?? '';
			oauthClientInfo = connection.info?.oauth_client_info ?? null;
			oauthClientId = connection.info?.oauth_client_id ?? '';
			oauthClientSecret = connection.info?.oauth_client_secret ?? '';
			oauthServerUrl = connection.info?.oauth_server_url ?? '';
			oauthScope = connection.info?.oauth_scope ?? '';
			oauthResourceParameter = connection.info?.oauth_resource_parameter ?? 'auto';

			enable = connection.config?.enable ?? true;
			functionNameFilterList = connection.config?.function_name_filter_list ?? '';
			accessGrants = connection.config?.access_grants ?? [];

			if (connection.info?.id) {
				await tick();
				id = connection.info.id;
			}
		}
	};

	$: if (show) {
		init();
	}

	$: if (show && type === 'mcp' && !edit && !oauthClientInfo && name) {
		id = slugify(name.trim());
	}
</script>

<Modal
	ariaLabel={edit ? $i18n.t('Edit Connection') : $i18n.t('Add Connection')}
	size="sm"
	bind:show
>
	<div>
		<div class=" flex justify-between dark:text-base-100 px-4 pt-3 pb-2">
			<h1 class="text-sm font-medium self-center">
				{#if edit}
					{$i18n.t('Edit Connection')}
				{:else}
					{$i18n.t('Add Connection')}
				{/if}
			</h1>

			<div class="flex items-center gap-3">
				<div class="flex gap-1.5 text-xs justify-end whitespace-nowrap">
					<button
						class=" hover:underline"
						type="button"
						on:click={() => {
							inputElement?.click();
						}}
					>
						{$i18n.t('Import')}
					</button>

					<button class=" hover:underline" type="button" on:click={exportHandler}>
						{$i18n.t('Export')}
					</button>
				</div>
				<AccessButton
					className="max-sm:[&>span]:sr-only"
					on:click={() => {
						showAccessControlModal = true;
					}}
				/>
				<button
					class="self-center"
					aria-label={$i18n.t('Close Configure Connection Modal')}
					on:click={() => {
						show = false;
					}}
				>
					<XMark className={'size-5'} />
				</button>
			</div>
		</div>

		<div class="flex flex-col md:flex-row w-full px-4 pb-4 md:space-x-4 dark:text-base-200">
			<div class=" flex flex-col w-full sm:flex-row sm:justify-center sm:space-x-6">
				<input
					bind:this={inputElement}
					type="file"
					hidden
					accept=".json"
					on:change={(e) => {
						importHandler(e);
					}}
				/>

				<form
					class="flex flex-col w-full"
					on:submit={(e) => {
						e.preventDefault();
						submitHandler();
					}}
				>
					<div>
						<div class="flex gap-2 mb-1.5">
							<div class="flex w-full justify-between items-center">
								<div class=" text-xs text-base-500">{$i18n.t('Type')}</div>

								<div class="">
									<button
										on:click={() => {
											type = ['', 'openapi'].includes(type) ? 'mcp' : 'openapi';
										}}
										type="button"
										class=" text-xs text-base-700 dark:text-base-300"
									>
										{#if ['', 'openapi'].includes(type)}
											{$i18n.t('settings.admin.integrations.openApi.label')}
										{:else if type === 'mcp'}
											{$i18n.t('settings.admin.integrations.mcp.label')}
											<span class="text-base-500">{$i18n.t('Streamable HTTP')}</span>
										{/if}
									</button>
								</div>
							</div>
						</div>

						<div class="flex gap-2">
							<div class="relative shrink-0 self-end mb-0.5">
								<input
									bind:this={profileImageInput}
									type="file"
									hidden
									accept={profileImageTypes.join(',')}
									on:change={profileImageHandler}
								/>
								<Tooltip content={$i18n.t('Upload')}>
									<button
										bind:this={profileImageButton}
										class="block size-7 overflow-hidden rounded-lg"
										type="button"
										aria-label={$i18n.t('Upload')}
										on:click={() => profileImageInput.click()}
									>
										<img src={profileImageSrc} alt="" class="size-full object-cover" />
									</button>
								</Tooltip>
								{#if profileImageUrl}
									<button
										class="absolute -end-1 -top-1 flex size-3.5 items-center justify-center rounded-full bg-base-0 text-base-500 shadow-sm hover:text-base-900 dark:bg-base-850 dark:text-base-400 dark:hover:text-base-0"
										type="button"
										aria-label={$i18n.t('Remove')}
										on:click={() => {
											profileImageUrl = '';
											profileImageButton.focus();
										}}
									>
										<XMark className="size-2.5" strokeWidth="2.5" />
									</button>
								{/if}
							</div>
							<div class="flex flex-col flex-1">
								<div class="flex justify-between mb-0.5">
									<label for="enter-name" class={`text-xs text-base-500`}>{$i18n.t('Name')}</label>
								</div>

								<div class="flex flex-1 items-center">
									<input
										id="enter-name"
										class={`w-full flex-1 text-sm ${inputClass}`}
										type="text"
										bind:value={name}
										placeholder={$i18n.t('Enter name')}
										autocomplete="off"
									/>
								</div>
							</div>
							<div class="flex flex-col flex-1">
								<div class="flex justify-between mb-0.5">
									<label for="enter-id" class={`text-xs text-base-500`}>
										{#if type === 'mcp'}
											{$i18n.t('Connection ID')}
										{:else}
											{$i18n.t('ID')}
											<span class={($settings?.highContrastMode ?? false) ? '' : 'opacity-50'}
												>({$i18n.t('optional')})</span
											>
										{/if}</label
									>
								</div>
								<Tooltip
									className="flex flex-1 items-center"
									tippyOptions={{ trigger: 'mouseenter focusin' }}
									content={type === 'mcp' && oauthAuthTypes.includes(auth_type)
										? edit
											? $i18n.t(
													'Identifies this connection in Open WebUI, separately from the OAuth client ID.'
												)
											: $i18n.t(
													'Generated from the name, or enter your own. Identifies this connection in Open WebUI, separately from the OAuth client ID.'
												)
										: ''}
								>
									<input
										id="enter-id"
										class={`w-full flex-1 text-sm font-mono ${inputClass}`}
										type="text"
										bind:value={id}
										placeholder="auto"
										autocomplete="off"
										required={type === 'mcp' && edit}
									/>
								</Tooltip>
							</div>
						</div>

						<div class="flex flex-col w-full mt-1 mb-1.5">
							<label for="description" class="sr-only">{$i18n.t('Description')}</label>

							<div class="flex-1">
								<input
									id="description"
									class={`w-full text-sm ${inputClass}`}
									type="text"
									bind:value={description}
									placeholder={$i18n.t('Enter description')}
									autocomplete="off"
								/>
							</div>
						</div>

						<div class="flex gap-2">
							<div class="flex flex-col w-full">
								<div class="flex justify-between mb-0.5">
									<label for="api-base-url" class={`text-xs text-base-500`}>{$i18n.t('URL')}</label>
								</div>

								<div class="flex flex-1 items-center">
									<input
										id="api-base-url"
										class={`w-full flex-1 text-sm ${inputClass}`}
										type="text"
										bind:value={url}
										placeholder={$i18n.t('API Base URL')}
										autocomplete="off"
										required
									/>

									<Tooltip content={verifyLabel} className="shrink-0 flex items-center me-1">
										<button
											class="self-center p-1 bg-transparent hover:bg-base-100 dark:hover:bg-base-850 rounded-lg transition"
											on:click={() => {
												verifyHandler();
											}}
											aria-label={verifyLabel}
											type="button"
										>
											<svg
												xmlns="http://www.w3.org/2000/svg"
												viewBox="0 0 20 20"
												fill="currentColor"
												class="w-4 h-4"
												aria-hidden="true"
											>
												<path
													fill-rule="evenodd"
													d="M15.312 11.424a5.5 5.5 0 01-9.201 2.466l-.312-.311h2.433a.75.75 0 000-1.5H3.989a.75.75 0 00-.75.75v4.242a.75.75 0 001.5 0v-2.43l.31.31a7 7 0 0011.712-3.138.75.75 0 00-1.449-.39zm1.23-3.723a.75.75 0 00.219-.53V2.929a.75.75 0 00-1.5 0V5.36l-.31-.31A7 7 0 003.239 8.188a.75.75 0 101.448.389A5.5 5.5 0 0113.89 6.11l.311.31h-2.432a.75.75 0 000 1.5h4.243a.75.75 0 00.53-.219z"
													clip-rule="evenodd"
												/>
											</svg>
										</button>
									</Tooltip>

									<Tooltip content={enable ? $i18n.t('Enabled') : $i18n.t('Disabled')}>
										<Switch
											bind:state={enable}
											ariaLabel={$i18n.t('Toggle whether current connection is active.')}
										/>
									</Tooltip>
								</div>
							</div>
						</div>

						<div class="flex gap-2 mt-2">
							<div class="flex flex-col w-full">
								<div class="flex justify-between items-center">
									<div class="flex gap-2 items-center">
										<label for="select-bearer-or-session" class={`text-xs text-base-500`}>
											{$i18n.t('Auth')}
										</label>
									</div>

									{#if oauthAuthTypes.includes(auth_type)}
										<div class="flex items-center gap-2">
											{#if oauthClientInfo}
												<div class="flex flex-col justify-end items-center shrink-0">
													<Tooltip
														content={edit
															? $i18n.t('Authorize OAuth')
															: $i18n.t('Please save the connection before authorizing OAuth')}
													>
														<button
															class=" text-xs underline dark:text-base-500 dark:hover:text-base-200 text-base-700 hover:text-base-900 disabled:opacity-50 disabled:no-underline transition"
															type="button"
															disabled={!edit}
															on:click={authorizeOAuthHandler}
														>
															{$i18n.t('Authorize OAuth')}
														</button>
													</Tooltip>
												</div>
											{/if}

											<div class="flex flex-col justify-end items-center shrink-0">
												<Tooltip
													content={oauthClientInfo
														? $i18n.t('Register Again')
														: $i18n.t('Register Client')}
												>
													<button
														class=" text-xs underline dark:text-base-500 dark:hover:text-base-200 text-base-700 hover:text-base-900 transition"
														type="button"
														on:click={() => {
															registerOAuthClientHandler();
														}}
													>
														{$i18n.t('Register Client')}
													</button>
												</Tooltip>
											</div>

											{#if !oauthClientInfo}
												<div
													class="text-xs font-normal px-1.5 rounded-md bg-yellow-500/20 text-yellow-700 dark:text-yellow-200"
												>
													{$i18n.t('Not Registered')}
												</div>
											{:else}
												<div
													class="text-xs font-normal px-1.5 rounded-md bg-green-500/20 text-green-700 dark:text-green-200"
												>
													{$i18n.t('Registered')}
												</div>
											{/if}
										</div>
									{/if}
								</div>

								<div class="flex gap-2">
									<div class="flex-shrink-0 self-start">
										<select
											id="select-bearer-or-session"
											class={`w-full text-sm ${selectClass}`}
											bind:value={auth_type}
										>
											<option value="none">{$i18n.t('None')}</option>

											<option value="bearer">{$i18n.t('Bearer')}</option>
											<option value="session">{$i18n.t('Session')}</option>

											<option value="system_oauth">{$i18n.t('OAuth')}</option>
											{#if type === 'mcp'}
												<option value="oauth_2.1">{$i18n.t('OAuth 2.1')}</option>
												<option value="oauth_2.1_static">{$i18n.t('OAuth 2.1 (Static)')}</option>
												<option value="oauth_2.1_cimd">{$i18n.t('OAuth 2.1 (CIMD)')}</option>
											{/if}
										</select>
									</div>

									<div class="flex flex-1 items-center">
										{#if auth_type === 'bearer'}
											<SensitiveInput
												bind:value={key}
												placeholder={$i18n.t('API Key')}
												required={false}
											/>
										{:else if auth_type === 'none'}
											<div class={`text-xs self-center translate-y-[1px] text-base-500`}>
												{$i18n.t('No authentication')}
											</div>
										{:else if auth_type === 'session'}
											<div class={`text-xs self-center translate-y-[1px] text-base-500`}>
												{$i18n.t('Forwards system user session credentials to authenticate')}
											</div>
										{:else if auth_type === 'system_oauth'}
											<div class={`text-xs self-center translate-y-[1px] text-base-500`}>
												{$i18n.t('Forwards system user OAuth access token to authenticate')}
											</div>
										{:else if auth_type === 'oauth_2.1'}
											<div
												class={`flex items-center text-xs self-center translate-y-[1px] text-base-500`}
											>
												{$i18n.t('Uses OAuth 2.1 Dynamic Client Registration')}
											</div>
										{:else if auth_type === 'oauth_2.1_cimd'}
											<div
												class={`flex items-center text-xs self-center translate-y-[1px] text-base-500`}
											>
												{$i18n.t(
													'Uses OAuth 2.1 Client ID Metadata Documents (needs a public HTTPS WEBUI_URL)'
												)}
											</div>
										{:else if auth_type === 'oauth_2.1_static'}
											<div class="flex flex-col gap-1.5 w-full mt-0.5">
												<SensitiveInput
													bind:value={oauthClientId}
													placeholder={$i18n.t('Client ID')}
													required={false}
												/>
												<SensitiveInput
													bind:value={oauthClientSecret}
													placeholder={$i18n.t('Client Secret')}
													required={false}
												/>
												<div class="flex flex-1 items-center">
													<input
														class={`w-full text-sm ${inputClass}`}
														type="text"
														bind:value={oauthServerUrl}
														placeholder={$i18n.t('OAuth Server URL')}
														autocomplete="off"
													/>
												</div>
											</div>
										{/if}
									</div>
								</div>
							</div>
						</div>

						<div class="flex items-center justify-between">
							<button
								type="button"
								class="flex items-center gap-1 text-xs text-base-500 dark:text-base-400 hover:text-base-700 dark:hover:text-base-200 transition mt-2"
								aria-expanded={showAdvanced}
								on:click={() => (showAdvanced = !showAdvanced)}
							>
								<svg
									xmlns="http://www.w3.org/2000/svg"
									viewBox="0 0 20 20"
									fill="currentColor"
									class="w-3 h-3 transition-transform {showAdvanced ? 'rotate-90' : ''}"
								>
									<path
										fill-rule="evenodd"
										d="M7.21 14.77a.75.75 0 01.02-1.06L11.168 10 7.23 6.29a.75.75 0 111.04-1.08l4.5 4.25a.75.75 0 010 1.08l-4.5 4.25a.75.75 0 01-1.06-.02z"
										clip-rule="evenodd"
									/>
								</svg>
								{$i18n.t('Advanced')}
							</button>
						</div>

						{#if showAdvanced}
							{#if ['', 'openapi'].includes(type)}
								<div class="flex items-center justify-between gap-3 mt-2">
									<div>
										<label for="forward-cookies" class="text-xs text-base-500">
											{$i18n.t('Forward cookies')}
										</label>
										<p class="text-xs text-base-500">
											{$i18n.t('Forward cookies from your Open WebUI request to this server.')}
										</p>
									</div>
									<Switch
										id="forward-cookies"
										ariaLabel={$i18n.t('Forward cookies')}
										bind:state={forwardCookies}
									/>
								</div>
							{/if}

							{#if ['', 'openapi'].includes(type)}
								<div class="flex gap-2 mt-2">
									<div class="flex flex-col w-full">
										<div class="flex justify-between items-center mb-0.5">
											<div class="flex gap-2 items-center">
												<label for="select-openapi-spec-type" class={`text-xs text-base-500`}>
													{$i18n.t('OpenAPI Spec')}
												</label>
											</div>
										</div>

										<div class="flex gap-2">
											<div class="flex-shrink-0 self-start">
												<select
													id="select-openapi-spec-type"
													class={`w-full text-sm ${selectClass}`}
													bind:value={spec_type}
												>
													<option value="url">{$i18n.t('URL')}</option>
													<option value="json">{$i18n.t('JSON')}</option>
												</select>
											</div>

											<div class="flex flex-1 items-center">
												{#if spec_type === 'url'}
													<div class="flex-1 flex items-center">
														<label for="url-or-path" class="sr-only"
															>{$i18n.t('openapi.json URL or Path')}</label
														>
														<input
															class={`w-full text-sm ${inputClass}`}
															type="text"
															id="url-or-path"
															bind:value={path}
															placeholder={$i18n.t('openapi.json URL or Path')}
															autocomplete="off"
															required
														/>
													</div>
												{:else if spec_type === 'json'}
													<div class={`text-xs w-full self-center translate-y-[1px] text-base-500`}>
														<label for="json-spec" class="sr-only">{$i18n.t('JSON Spec')}</label>
														<textarea
															id="json-spec"
															class={`w-full text-sm ${inputClass}`}
															bind:value={spec}
															placeholder={$i18n.t('JSON Spec')}
															autocomplete="off"
															required
															rows="5"
														/>
													</div>
												{/if}
											</div>
										</div>

										{#if ['', 'url'].includes(spec_type)}
											<div class={`text-xs mt-1 text-base-500`}>
												{$i18n.t(`WebUI will make requests to "{{url}}"`, {
													url: path.includes('://')
														? path
														: `${url}${path.startsWith('/') ? '' : '/'}${path}`
												})}
											</div>
										{/if}
									</div>
								</div>
							{/if}

							{#if type === 'mcp' && oauthAuthTypes.includes(auth_type)}
								<div class="flex gap-2 mt-2">
									<div class="flex flex-col w-full">
										<label for="oauth-scope" class={`mb-0.5 text-xs text-base-500`}
											>{$i18n.t('OAuth Scopes')}</label
										>

										<div class="flex flex-1 items-center">
											<input
												id="oauth-scope"
												class={`w-full text-sm ${inputClass}`}
												type="text"
												bind:value={oauthScope}
												placeholder={$i18n.t('Use discovered scopes')}
												autocomplete="off"
											/>
										</div>
									</div>
								</div>

								<div class="flex gap-2 mt-2">
									<div class="flex flex-col w-full">
										<label for="oauth-resource-parameter" class={`mb-0.5 text-xs text-base-500`}
											>{$i18n.t('OAuth Resource Parameter')}</label
										>

										<div class="flex flex-1 items-center">
											<select
												id="oauth-resource-parameter"
												class={`w-full text-sm ${selectClass}`}
												bind:value={oauthResourceParameter}
											>
												<option value="auto">{$i18n.t('Automatic')}</option>
												<option value="include">{$i18n.t('Include')}</option>
												<option value="omit">{$i18n.t('Omit')}</option>
											</select>
										</div>
									</div>
								</div>
							{/if}

							<div class="flex gap-2 mt-2">
								<div class="flex flex-col w-full">
									<label
										for="headers-input"
										class={`mb-0.5 text-xs text-base-500
								`}>{$i18n.t('Headers')}</label
									>

									<div class="flex-1">
										<Tooltip
											content={$i18n.t(
												'Enter additional headers in JSON format (e.g. {"X-Custom-Header": "value"}'
											)}
										>
											<Textarea
												id="headers-input"
												className="w-full text-sm outline-hidden"
												bind:value={headers}
												placeholder={$i18n.t('Enter additional headers in JSON format')}
												required={false}
												minSize={30}
											/>
										</Tooltip>
									</div>
								</div>
							</div>

							<div class="flex flex-col w-full mt-2">
								<label for="function-name-filter-list" class={`mb-0.5 text-xs text-base-500`}
									>{$i18n.t('Function Name Filter List')}</label
								>

								<div class="flex-1">
									<input
										id="function-name-filter-list"
										class={`w-full text-sm ${inputClass}`}
										type="text"
										bind:value={functionNameFilterList}
										placeholder={$i18n.t('Enter function name filter list (e.g. func1, !func2)')}
										autocomplete="off"
									/>
								</div>
							</div>
						{/if}
					</div>

					<div class="flex justify-between items-center pt-3 text-xs">
						<div>
							{#if edit}
								<button
									class="px-1 py-1.5 text-xs text-base-500 hover:text-base-700 dark:text-base-400 dark:hover:text-base-200 hover:underline transition"
									type="button"
									on:click={() => {
										showDeleteConfirmDialog = true;
									}}
								>
									{$i18n.t('Delete')}
								</button>
							{/if}
						</div>

						<button
							class="flex h-7 shrink-0 items-center justify-center gap-1.5 rounded-lg bg-base-900 px-2.5 text-xs font-normal text-base-0 transition hover:bg-base-1000 disabled:opacity-60 dark:bg-base-100 dark:text-base-900 dark:hover:bg-base-0 disabled:cursor-not-allowed"
							type="submit"
							disabled={loading}
						>
							{$i18n.t('Save')}

							{#if loading}
								<span class="shrink-0">
									<Spinner className="size-3" />
								</span>
							{/if}
						</button>
					</div>
				</form>
			</div>
		</div>
	</div>
</Modal>

<AccessControlModal bind:show={showAccessControlModal} bind:accessGrants allowTeams={false} />

<ConfirmDialog
	bind:show={showDeleteConfirmDialog}
	message={$i18n.t(
		'Are you sure you want to delete this connection? This action cannot be undone.'
	)}
	confirmLabel={$i18n.t('Delete')}
	on:confirm={() => {
		onDelete();
		show = false;
	}}
/>
