require "json"
require "logger"

module InfinitoLogLimits
  LONGEST_LINE = 14_000
  LONGEST_FIELDS = [200, 100].freeze
  KEPT_END = 60
  BLANKS = /[[:space:]\0]+/
  UNLOGGED = %w[params query query_string query_variables variables].freeze
  BEFORE_END_OF_SENTENCE = /[^"'\])>,:;.]/
  TOKEN_IN_PATH = %r{(/-/(?:namespace/\d+/)?(?:invites|sent_notifications)/)[^/"']+}

  module Entry
    def write(entry)
      super(InfinitoLogLimits.fit(entry))
    end
  end

  module BrokenRequest
    def title(options = {})
      InfinitoLogLimits.fit_title(super)
    end
  end

  # @param entry [String] what one log call writes: a JSON object or plain text
  # @return [String] the same entry without the request's query, each line short enough for one container log line
  def self.fit(entry)
    text = readable(entry)
    fields = parse(text)
    fields ? "#{fit_fields(fields)}\n" : text.gsub(/^.+$/) { |line| fit_text(line) }
  end

  # @param title [String] what Puma reports about a broken request, its request line in quotes
  # @return [String] the title without the request's query, short enough for one container log line
  def self.fit_title(title)
    fit_text(readable(title).sub(/\?.*(?=" - \()/m, ""))
  end

  def self.readable(bytes)
    bytes.to_s.dup.force_encoding(Encoding::UTF_8).scrub
  end

  def self.parse(text)
    fields = JSON.parse(text)
    fields if fields.is_a?(Hash)
  rescue JSON::ParserError
    nil
  end

  def self.fit_fields(fields)
    fields = clean(fields)
    LONGEST_FIELDS.each do |longest|
      fields = fields.transform_values { |value| cut(value, longest) } if size(fields) > LONGEST_LINE
    end
    size(fields) > LONGEST_LINE ? fit_text(generate(fields)) : generate(fields)
  end

  # @param value [Object] one value of a JSON entry
  # @return [Object] the value as valid UTF-8, without what a visitor or a mail puts into an address besides its path
  def self.clean(value)
    case value
    when Hash then value.except(*UNLOGGED).to_h { |name, inner| [readable(name), clean(inner)] }
    when Array then value.map { |inner| clean(inner) }
    when String then clean_text(readable(value))
    else value
    end
  end

  # @param text [String] text that may quote addresses, a question mark without an address stays
  # @return [String] the text without the query and the token of each address in it
  def self.clean_text(text)
    text.gsub(/\S+/) do |word|
      address, _mark, query = word.partition("?")
      last = address.include?("/") && query.rindex(BEFORE_END_OF_SENTENCE)
      word = address + query[(last + 1)..] if last
      word.gsub(TOKEN_IN_PATH, '\1[FILTERED]')
    end
  end

  def self.fit_text(line)
    line = clean_text(line).sub(/\A\s*(?=\{)/, "text: ")
    size(line) > LONGEST_LINE ? cut(line, LONGEST_FIELDS.first) : line
  end

  # @return [Integer] the bytes the value takes after gitlab-logger wrote it as JSON, where <, > and & take six
  def self.size(value)
    json = generate(value)
    json.bytesize + (5 * json.count("<>&\u2028\u2029"))
  end

  def self.cut(value, longest)
    text = value.is_a?(String) ? value : generate(value)
    return value if text.length <= longest

    text = text.gsub(BLANKS, " ")
    text.length <= longest ? text : "#{text[0, longest - KEPT_END]}...#{text[-KEPT_END, KEPT_END]}"
  end

  def self.generate(value)
    JSON.generate(value, allow_nan: true)
  end
end

if defined?(Puma::Server)
  Puma::ErrorLogger.instance_method(:title)
  Puma::ErrorLogger.prepend(InfinitoLogLimits::BrokenRequest)
end
Logger::LogDevice.prepend(InfinitoLogLimits::Entry)
