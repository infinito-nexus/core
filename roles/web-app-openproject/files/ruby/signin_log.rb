# frozen_string_literal: true

require "puma/error_logger"

module InfinitoSigninLog
  LINE_BYTES = 16_000
  HALF_NAME_CHARACTERS = 128
  PARAMETER_CHARACTERS = 2_000
  ACCOUNT_FIELDS = %w[login admin password].freeze
  PATH_SECRET = %r{(?<=[/-])\h{32,}}
  WORD_WITH_QUERY = /([^\s?]+)(\?(?:\\\S|[^\s"'\\])*)?/

  module OneLine
    def call(...)
      line = InfinitoSigninLog.without_secrets(super.scrub.chomp)
      line = line.gsub(/[[:cntrl:]]/) { |character| character.dump[1..-2] }
      "#{line.byteslice(0, LINE_BYTES).scrub('')}\n"
    end
  end

  module TriedAccount
    def flash_error_message(...)
      tried = action_name == "change_password" ? @user&.login || params[:password_change_user] : params[:username]
      params[:username] = InfinitoSigninLog.short(tried)
      super
    end
  end

  module SafeParameters
    def parameters
      sent = request.media_type.to_s.end_with?("json") ? request.POST : {}
      super.merge(params: InfinitoSigninLog.filtered(sent)[0, PARAMETER_CHARACTERS])
    end
  end

  module ReadableRequest
    def fallback_to_html_format_if_invalid_mime_type(request)
      super
    rescue StandardError
      request.set_header "HTTP_ACCEPT", "text/html"
    end
  end

  module ShortTitle
    def title(options = {})
      super(options.merge(error: options[:error]&.class)).byteslice(0, LINE_BYTES).scrub("")
    end

    def request_title(request)
      request.env.values_at("REQUEST_METHOD", "REQUEST_PATH").join(" ")
    end
  end

  module_function

  # @param text [String] text of a log line
  # @return [String] the same text without the query strings and the secrets of its paths and addresses
  def without_secrets(text)
    text.gsub(WORD_WITH_QUERY) { |word| $1.include?("/") ? $1.gsub(PATH_SECRET, "[FILTERED]") : word }
  end

  # @param sent [Hash] parameters of a request
  # @return [String] the ones of ACCOUNT_FIELDS that hold a single value, without secrets
  def filtered(sent)
    account = sent.slice(*ACCOUNT_FIELDS).reject { |_, value| value.is_a?(Enumerable) }
    ActiveSupport::ParameterFilter.new(Rails.application.config.filter_parameters).filter(account).to_s
  end

  # @param name [String, nil] account name as the visitor sent it
  # @return [String] the name OpenProject looks up, or the start and the end of an overlong one
  def short(name)
    name = name.to_s.dup.force_encoding(Encoding::UTF_8).scrub.strip
    return name if name.size <= 2 * HALF_NAME_CHARACTERS

    "#{name[0, HALF_NAME_CHARACTERS]}...#{name[-HALF_NAME_CHARACTERS..]}"
  end

  # @param request [ActionDispatch::Request] request of the visitor
  # @return [String, nil] user name of its basic credentials, when they hold a password too
  def basic_name(request)
    basic = ActionController::HttpAuthentication::Basic
    name, password = basic.user_name_and_password(request) if basic.has_basic_credentials?(request)
    name unless password.to_s.empty?
  end

  # @param env [Hash] Rack environment of a request whose API credentials were refused
  def refused_api_credentials(env)
    request = ActionDispatch::Request.new(env)
    return if request.authorization.to_s.empty?

    Rails.logger.warn "Failed login for #{short(basic_name(request)).inspect} from #{request.remote_ip} " \
                      "at #{Time.now.utc}: invalid API credentials"
  end

  # @param context [Hash] context of a request line, with the controller that answered
  # @return [Hash] the fields the line gets
  def request_fields(context)
    request = context[:controller]&.request
    client = request && (request.parameters[:client_id] || basic_name(request))
    client.is_a?(String) ? { client_id: short(client).inspect } : {}
  end

  # @param target [Module] class or module of OpenProject or one of its libraries
  # @param wrapper [Module] module whose methods all override one of the target
  # @raise [NameError] when the target has no such method, so the wrapper would never run
  def wrap(target, wrapper)
    missing = wrapper.instance_methods(false).reject do |name|
      target.method_defined?(name) || target.private_method_defined?(name)
    end
    raise NameError, "#{wrapper} finds no #{missing.join(', ')} in #{target}" if missing.any?

    target.prepend(wrapper)
  end

  # @param pages [#call] Rack application that renders the error pages
  # @return [Proc] the same application, which logs only the class of an error that breaks a page
  # @raise [ArgumentError] when OpenProject sets no such application
  def error_pages(pages)
    raise ArgumentError, "OpenProject sets no exceptions_app that InfinitoSigninLog can wrap" if pages.nil?

    lambda do |env|
      pages.call(env)
    rescue StandardError => error
      Rails.logger.error "Error page failed: #{error.class}"
      [500, { ActionDispatch::Constants::X_CASCADE => "pass" }, []]
    end
  end
end

InfinitoSigninLog.wrap(Rails.logger.formatter.singleton_class, InfinitoSigninLog::OneLine)
InfinitoSigninLog.wrap(Puma::ErrorLogger, InfinitoSigninLog::ShortTitle)
InfinitoSigninLog.wrap(ActionDispatch::ShowExceptions, InfinitoSigninLog::ReadableRequest)
InfinitoSigninLog.wrap(GrapeLogging::Middleware::RequestLogger, InfinitoSigninLog::SafeParameters)
Rails.application.config.log_tags += [:remote_ip]
Rails.application.config.exceptions_app = InfinitoSigninLog.error_pages(Rails.application.config.exceptions_app)
Rails.application.config.action_dispatch.log_rescued_responses = false
Rails.application.config.lograge.base_controller_class = %w[ActionController::Base ActionController::API]
Rails.application.config.to_prepare { InfinitoSigninLog.wrap(Accounts::UserLogin, InfinitoSigninLog::TriedAccount) }
OpenProject::Logging.add_payload_extender { |context| InfinitoSigninLog.request_fields(context) }
OpenProject::Authentication::Manager.before_failure { |env, _options| InfinitoSigninLog.refused_api_credentials(env) }
