# frozen_string_literal: true

Puma = Module.new

class PumaErrorLogger
  def info(options)
    puts title(options)
  end

  def title(options)
    "#{options[:text]} (#{request_title(options[:req])}): #{options[:error].inspect}"
  end

  def request_title(request)
    %w[REQUEST_METHOD REQUEST_PATH QUERY_STRING HTTP_X_FORWARDED_FOR].map { |key| request.env[key] }.join(" ")
  end
end

# @param name [String] file the initializer asks for
def require(name)
  Puma.const_set(:ErrorLogger, PumaErrorLogger) if name == "puma/error_logger"
end

module Rails
  LOGGER = Logger.new($stdout, formatter: Logger::Formatter.new)
  CONFIG = OpenStruct.new(
    lograge: OpenStruct.new, action_dispatch: OpenStruct.new, log_tags: [:request_id],
    filter_parameters: [/passw|token/i], exceptions_app: ->(env) { raise env.fetch("breaks the page") }
  )

  def CONFIG.to_prepare
    yield
  end

  def self.logger
    LOGGER
  end

  def self.application
    OpenStruct.new(config: CONFIG)
  end
end

module ActiveSupport
  class ParameterFilter
    def initialize(patterns)
      @patterns = patterns
    end

    def filter(params)
      params.to_h { |key, value| [key, @patterns.any? { |pattern| pattern.match?(key) } ? "[FILTERED]" : value] }
    end
  end
end

module ActionDispatch
  module Constants
    X_CASCADE = "x-cascade"
  end

  module DebugExceptions
    def self.log(error)
      Rails.logger.fatal(error.message) unless Rails.application.config.action_dispatch.log_rescued_responses == false
    end
  end

  class ShowExceptions
    def initialize(pages)
      @pages = pages
    end

    def answer(request)
      fallback_to_html_format_if_invalid_mime_type(request)
      @pages.call(request.env)
    rescue StandardError => error
      $stdout.puts "Error during failsafe response: #{error}"
    end

    private

    def fallback_to_html_format_if_invalid_mime_type(request)
      request.formats
    end
  end

  Request = Struct.new(:env) do
    def formats
      raise ArgumentError, "unknown encoding name - forged"
    end

    def set_header(name, value)
      env[name] = value
    end

    def request_parameters
      env.fetch("form", {})
    end

    def parameters
      env.fetch("query", {}).merge(request_parameters)
    end

    def request_id
      "82f2b417"
    end

    def authorization
      env["HTTP_AUTHORIZATION"]
    end

    def remote_ip
      env["REMOTE_ADDR"]
    end
  end
end

module ActionController
  Base = Class.new(Struct.new(:request, :params))
  API = Class.new(Struct.new(:request, :params))

  module HttpAuthentication
    module Basic
      def self.has_basic_credentials?(request)
        request.authorization.to_s.start_with?("Basic ")
      end

      def self.user_name_and_password(request)
        request.authorization.delete_prefix("Basic ").unpack1("m").split(":", 2)
      end
    end
  end
end

module OpenProject
  module Logging
    def self.add_payload_extender(&block)
      (@extenders ||= []) << block
    end

    def self.extend_payload!(payload, context)
      @extenders.reduce(payload) { |fields, extender| fields.merge(extender.call(context)) }
    end
  end

  module Authentication
    class Manager
      def self.before_failure(&block)
        @hook = block
      end

      def self.refuse(env)
        @hook.call(env, {})
      end
    end
  end
end

module GrapeLogging
  module Middleware
    RequestLogger = Class.new(Struct.new(:request)) do
      def parameters
        { status: 200, params: request.GET.merge(request.POST) }
      end
    end
  end
end

module Lograge
  # @param controller [Object] controller that answered a request
  # @return [Hash] fields OpenProject adds to its request line
  def self.custom_payload(controller)
    watched = Rails.application.config.lograge.base_controller_class.map { |name| Module.nesting.last.const_get(name) }
    return {} unless watched.any? { |base| controller.is_a?(base) }

    OpenProject::Logging.extend_payload!({}, { controller: controller })
  end
end

module Accounts
  module UserLogin
    def flash_error_message(log_reason:)
      Rails.logger.warn "Failed login for #{params[:username].to_s.inspect} from #{address}: #{log_reason}"
    end
  end
end

Form = Struct.new(:params, :address, :action_name, :user) do
  include Accounts::UserLogin

  def initialize(...)
    super
    @user = user
  end
end
