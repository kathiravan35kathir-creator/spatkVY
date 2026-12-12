using System.Text.Json;
using Microsoft.Data.Sqlite;
using SparkVy.ApiClient;

namespace SparkVy.Core.Cache;

/// <summary>
/// Local SQLite copy of master data (clients, contacts, test catalogue) for instant search at the counter and
/// read-only use while the network is down. Filled from GET /sync?since=…; never written to by the user, so
/// there is nothing to merge back. Stored under %LOCALAPPDATA%\SparkVy.
/// </summary>
public sealed class LocalCache : IDisposable
{
    private static readonly JsonSerializerOptions Json = new(JsonSerializerDefaults.Web);
    private readonly SqliteConnection _db;

    public LocalCache(string path)
    {
        _db = new SqliteConnection(new SqliteConnectionStringBuilder { DataSource = path, Mode = SqliteOpenMode.ReadWriteCreate }.ToString());
        _db.Open();
        Exec("""
            CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS clients (id TEXT PRIMARY KEY, search TEXT NOT NULL, active INTEGER NOT NULL, json TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS contacts (id TEXT PRIMARY KEY, client_id TEXT NOT NULL, json TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS contacts_client ON contacts(client_id);
            CREATE TABLE IF NOT EXISTS test_types (id TEXT PRIMARY KEY, sort TEXT NOT NULL, active INTEGER NOT NULL, json TEXT NOT NULL);
            """);
    }

    public DateTimeOffset? LastSync =>
        Scalar("SELECT value FROM meta WHERE key = 'last_sync'") is string s && DateTimeOffset.TryParse(s, out var d) ? d : null;

    /// <summary>Pulls everything changed since the last sync. Returns the number of rows updated.</summary>
    public async Task<int> SyncAsync(ISparkVyApi api, CancellationToken ct = default)
    {
        var data = await api.Sync_retrieveAsync(LastSync, ct);
        return Apply(data);
    }

    internal int Apply(Sync data)
    {
        var count = 0;
        using var tx = _db.BeginTransaction();
        foreach (var c in data.Clients ?? [])
        {
            var search = string.Join(" ", c.Party_name, c.Party_code, c.Phone_number, c.Email, c.Gst_number, c.Billing_city).ToLowerInvariant();
            Exec("INSERT OR REPLACE INTO clients VALUES ($id, $search, $active, $json)",
                ("$id", c.Id.ToString()), ("$search", search), ("$active", c.Is_active ? 1 : 0), ("$json", JsonSerializer.Serialize(c, Json)));
            count++;
        }
        foreach (var c in data.Contacts ?? [])
        {
            Exec("INSERT OR REPLACE INTO contacts VALUES ($id, $client, $json)",
                ("$id", c.Id.ToString()), ("$client", c.Customer.ToString()), ("$json", JsonSerializer.Serialize(c, Json)));
            count++;
        }
        foreach (var t in data.Test_types ?? [])
        {
            Exec("INSERT OR REPLACE INTO test_types VALUES ($id, $sort, $active, $json)",
                ("$id", t.Id.ToString()), ("$sort", t.Name.ToLowerInvariant()), ("$active", t.Is_active && t.Current_version > 0 ? 1 : 0),
                ("$json", JsonSerializer.Serialize(t, Json)));
            count++;
        }
        Exec("INSERT OR REPLACE INTO meta VALUES ('last_sync', $v)", ("$v", data.Server_time.ToString("O")));
        tx.Commit();
        return count;
    }

    public IReadOnlyList<ClientList> SearchClients(string? text, int limit = 30)
    {
        var words = (text ?? "").ToLowerInvariant().Split(' ', StringSplitOptions.RemoveEmptyEntries);
        var where = string.Concat(words.Select((_, i) => $" AND search LIKE $w{i}"));
        var args = words.Select((w, i) => ($"$w{i}", (object)$"%{w}%")).Append(("$limit", limit)).ToArray();
        return Query<ClientList>($"SELECT json FROM clients WHERE active = 1{where} ORDER BY search LIMIT $limit", args);
    }

    public IReadOnlyList<SyncContact> ContactsFor(Guid clientId) =>
        Query<SyncContact>("SELECT json FROM contacts WHERE client_id = $c", ("$c", clientId.ToString()))
            .OrderByDescending(c => c.Is_primary).ThenBy(c => c.Name).ToList();

    public IReadOnlyList<TestType> ActiveTestTypes() =>
        Query<TestType>("SELECT json FROM test_types WHERE active = 1 ORDER BY sort");

    public void Clear() => Exec("DELETE FROM clients; DELETE FROM contacts; DELETE FROM test_types; DELETE FROM meta;");

    public void Dispose() => _db.Dispose();

    private List<T> Query<T>(string sql, params (string Name, object Value)[] args)
    {
        using var cmd = Command(sql, args);
        using var reader = cmd.ExecuteReader();
        var rows = new List<T>();
        while (reader.Read())
            rows.Add(JsonSerializer.Deserialize<T>(reader.GetString(0), Json)!);
        return rows;
    }

    private object? Scalar(string sql)
    {
        using var cmd = Command(sql);
        return cmd.ExecuteScalar();
    }

    private void Exec(string sql, params (string Name, object Value)[] args)
    {
        using var cmd = Command(sql, args);
        cmd.ExecuteNonQuery();
    }

    private SqliteCommand Command(string sql, params (string Name, object Value)[] args)
    {
        var cmd = _db.CreateCommand();
        cmd.CommandText = sql;
        foreach (var (name, value) in args)
            cmd.Parameters.AddWithValue(name, value);
        return cmd;
    }
}
