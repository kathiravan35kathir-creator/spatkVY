using System.Collections.Concurrent;
using System.Reflection;
using System.Runtime.Serialization;
using System.Text.Json;
using System.Text.Json.Serialization;

namespace SparkVy.ApiClient;

/// <summary>
/// Reads and writes enums by their [EnumMember] wire value ("in_testing", "01", ""), which .NET 8's
/// JsonStringEnumConverter ignores. An unknown or blank value reads as the enum's default instead of failing,
/// so a new status added on the server cannot crash an older desktop build.
/// scripts/generate-api-client.ps1 swaps this in for JsonStringEnumConverter in the generated client.
/// </summary>
public sealed class EnumMemberConverter : JsonConverterFactory
{
    public override bool CanConvert(Type typeToConvert) =>
        typeToConvert.IsEnum || Nullable.GetUnderlyingType(typeToConvert)?.IsEnum == true;

    public override JsonConverter CreateConverter(Type typeToConvert, JsonSerializerOptions options)
    {
        var underlying = Nullable.GetUnderlyingType(typeToConvert);
        var type = underlying is null
            ? typeof(Converter<>).MakeGenericType(typeToConvert)
            : typeof(NullableConverter<>).MakeGenericType(underlying);
        return (JsonConverter)Activator.CreateInstance(type)!;
    }

    public static string ToWire<T>(T value) where T : struct, Enum => Map<T>.ToWire.TryGetValue(value, out var s) ? s : value.ToString();

    public static T FromWire<T>(string? value) where T : struct, Enum =>
        value is not null && Map<T>.FromWire.TryGetValue(value, out var e) ? e : default;

    private static class Map<T> where T : struct, Enum
    {
        public static readonly Dictionary<T, string> ToWire = new();
        public static readonly Dictionary<string, T> FromWire = new(StringComparer.OrdinalIgnoreCase);

        static Map()
        {
            foreach (var field in typeof(T).GetFields(BindingFlags.Public | BindingFlags.Static))
            {
                var value = (T)field.GetValue(null)!;
                var wire = field.GetCustomAttribute<EnumMemberAttribute>()?.Value ?? field.Name;
                ToWire[value] = wire;
                FromWire.TryAdd(wire, value);
                FromWire.TryAdd(field.Name, value);
            }
        }
    }

    private sealed class Converter<T> : JsonConverter<T> where T : struct, Enum
    {
        public override T Read(ref Utf8JsonReader reader, Type typeToConvert, JsonSerializerOptions options) =>
            reader.TokenType == JsonTokenType.String ? FromWire<T>(reader.GetString()) : default;

        public override void Write(Utf8JsonWriter writer, T value, JsonSerializerOptions options) =>
            writer.WriteStringValue(ToWire(value));
    }

    private sealed class NullableConverter<T> : JsonConverter<T?> where T : struct, Enum
    {
        public override T? Read(ref Utf8JsonReader reader, Type typeToConvert, JsonSerializerOptions options) =>
            reader.TokenType == JsonTokenType.Null ? null : FromWire<T>(reader.GetString());

        public override void Write(Utf8JsonWriter writer, T? value, JsonSerializerOptions options)
        {
            if (value is null) writer.WriteNullValue();
            else writer.WriteStringValue(ToWire(value.Value));
        }
    }
}
