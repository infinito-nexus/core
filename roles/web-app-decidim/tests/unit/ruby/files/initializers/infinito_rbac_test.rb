# frozen_string_literal: true

require "minitest/autorun"

module ActiveSupport
  class CurrentAttributes
    def self.attribute(name)
      singleton_class.attr_accessor(name)
    end
  end

  module Notifications
    def self.subscribers = (@subscribers ||= {})

    def self.subscribe(name, &block)
      subscribers[name] = block
    end
  end
end

module Rails
  Configuration = Struct.new(:application) do
    def after_initialize = yield

    def to_prepare = yield
  end

  def self.application = Struct.new(:config).new(Configuration.new)
end

module Decidim
  User = Struct.new(:id, :email, :admin, :roles, :provider, :saved) do
    def self.accounts = (@accounts ||= {})

    def self.find_by(id:) = accounts[id]

    def identities
      stored = provider
      Object.new.tap { |list| list.define_singleton_method(:exists?) { |provider:| provider == stored } }
    end

    def changed? = true

    def save!(validate:)
      self.saved = !validate
    end
  end

  module Devise
    class OmniauthRegistrationsController
      Request = Struct.new(:env)

      attr_reader :request

      def self.before_action(&block)
        define_method(:before, &block)
      end

      def initialize(env)
        @request = Request.new(env)
      end
    end
  end
end

class Hash
  def deep_symbolize_keys
    to_h { |key, value| [key.to_sym, value.is_a?(Hash) ? value.deep_symbolize_keys : value] }
  end
end

ENV.update(
  "OIDC_ENABLED" => "true",
  "OIDC_GROUPS_CLAIM" => "groups",
  "OIDC_ADMIN_GROUP" => "/decidim/administrator",
  "OIDC_USER_MANAGER_GROUP" => "/decidim/user-manager",
  "DECIDIM_BOOTSTRAP_ADMIN_EMAIL" => "administrator@example.org"
)
load File.expand_path("../../../../../files/ruby/initializers/infinito_rbac.rb", __dir__)

class DecidimRoleGroupsTest < Minitest::Test
  EVENTS = %w[decidim.user.omniauth_registration decidim.user.omniauth_login].freeze

  # @param event [String] the notification Decidim publishes
  # @param answer [Array<String>, nil] groups in the answer of the platform, nil for a posted form
  # @param form [Array<String>] groups the browser claims in the form
  # @param account [Hash] fields of the account that differ from an ordinary member's
  # @return [Decidim::User] the account after the request
  def sign_in(event, answer:, form: [], **account)
    user = Decidim::User.new(
      id: 1, email: "biber@example.org", admin: false, roles: [], provider: "openid_connect", **account
    )
    Decidim::User.accounts[1] = user
    env = answer.nil? ? {} : { "omniauth.auth" => { "extra" => { "raw_info" => { "groups" => answer } } } }
    Decidim::Devise::OmniauthRegistrationsController.new(env).before
    ActiveSupport::Notifications.subscribers.fetch(event).call(
      event,
      { user_id: 1, provider: "openid_connect", raw_data: { "extra" => { "raw_info" => { "groups" => form } } } }
    )
    user
  end

  def test_groups_of_the_platform_answer_set_the_rights
    EVENTS.each do |event|
      assert sign_in(event, answer: ["/decidim/administrator"]).admin
      assert_equal ["user_manager"], sign_in(event, answer: ["/decidim/user-manager"]).roles
    end
  end

  def test_groups_the_browser_claims_give_nothing
    EVENTS.each do |event|
      [nil, []].each do |answer|
        user = sign_in(event, answer: answer, form: ["/decidim/administrator", "/decidim/user-manager"])
        refute user.admin
        assert_empty user.roles
      end
    end
  end

  def test_leaving_the_groups_takes_the_rights_away
    user = sign_in(EVENTS.last, answer: [], admin: true, roles: ["user_manager"])
    refute user.admin
    assert_empty user.roles
    assert user.saved
  end

  def test_the_administrator_of_the_deploy_and_local_accounts_stay_as_they_are
    assert sign_in(EVENTS.last, answer: [], admin: true, email: "Administrator@example.org").admin
    assert sign_in(EVENTS.last, answer: [], admin: true, provider: "developer").admin
  end
end
