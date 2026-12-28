-- What lets a tool such as Claude read one owner's recordings at /mcp. It is no device, so that a
-- tool's token cannot upload pages or open the API, and a phone's token cannot open /mcp.
CREATE TABLE tool_token (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    owner_id uuid NOT NULL REFERENCES owner,
    name text NOT NULL,
    -- SHA-256 of the token's text. The token itself is never stored.
    token_hash bytea NOT NULL UNIQUE CHECK (octet_length(token_hash) = 32),
    created_at timestamptz NOT NULL DEFAULT now(),
    last_used_at timestamptz,
    revoked_at timestamptz
);
