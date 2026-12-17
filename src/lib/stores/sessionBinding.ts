type Challenge = { challenge: string; issued_at: number; register: boolean };

function openKeys(): Promise<IDBDatabase> {
	return new Promise((resolve, reject) => {
		const request = indexedDB.open('webui-session-binding', 1);
		request.onupgradeneeded = () => request.result.createObjectStore('keys');
		request.onsuccess = () => resolve(request.result);
		request.onerror = () => reject(request.error);
	});
}

async function browserKey(register: boolean): Promise<CryptoKeyPair | undefined> {
	const db = await openKeys();
	try {
		const keys = await new Promise<CryptoKeyPair | undefined>((resolve, reject) => {
			const request = db.transaction('keys').objectStore('keys').get('browser');
			request.onsuccess = () => resolve(request.result);
			request.onerror = () => reject(request.error);
		});
		// Losing the key requires a new login. Only an enrollment may create one.
		if (keys || !register) return keys;
		const pair = await crypto.subtle.generateKey({ name: 'ECDSA', namedCurve: 'P-256' }, false, [
			'sign',
			'verify'
		]);
		await new Promise<void>((resolve, reject) => {
			const tx = db.transaction('keys', 'readwrite');
			tx.oncomplete = () => resolve();
			tx.onabort = () => reject(tx.error);
			tx.objectStore('keys').add(pair, 'browser');
		});
		return pair;
	} finally {
		db.close();
	}
}

function base64(data: ArrayBuffer) {
	return btoa(String.fromCharCode(...new Uint8Array(data)));
}

export async function signBrowserChallenge({ challenge, issued_at, register }: Challenge) {
	if (!/^[a-f0-9]{64}$/.test(challenge)) throw new Error('Invalid browser challenge.');
	try {
		const keys = await browserKey(register);
		if (!keys) return null;
		const signature = await crypto.subtle.sign(
			{ name: 'ECDSA', hash: 'SHA-256' },
			keys.privateKey,
			new TextEncoder().encode(challenge)
		);
		return {
			issued_at,
			signature: base64(signature),
			public_key: register
				? base64(await crypto.subtle.exportKey('raw', keys.publicKey))
				: undefined
		};
	} catch {
		throw new Error('Browser session binding requires Web Crypto and access to site storage.');
	}
}
