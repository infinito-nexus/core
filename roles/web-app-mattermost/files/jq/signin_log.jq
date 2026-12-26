# Param: $limit - most characters a field of a line keeps
def first_of(candidates): first(candidates | select(. != null and . != ""));

fromjson?
| select(
    .event_name
    | IN(
        "assignBot",
        "completeOAuth",
        "convertBotToUser",
        "convertUserToBot",
        "createBot",
        "createUser",
        "createUserAccessToken",
        "deleteUser",
        "demoteUserToGuest",
        "disableUserAccessToken",
        "enableUserAccessToken",
        "getAccessToken",
        "localDeleteUser",
        "localPermanentDeleteAllUsers",
        "login",
        "loginWithDesktopToken",
        "patchRole",
        "promoteGuestToUser",
        "rejectExpiredUserAccessToken",
        "resetPassword",
        "revokeUserAccessToken",
        "rotateUserAccessToken",
        "sendPasswordReset",
        "switchAccountType",
        "updateBotActive",
        "updatePassword",
        "updateUserActive",
        "updateUserAuth",
        "updateUserMfa",
        "updateUserRoles"
      )
  )
| .event as { parameters: $given, prior_state: $before, resulting_state: $after }
| {
    event: .event_name,
    status: .status,
    address: .actor.ip_address,
    account: [first_of(
      (if .event_name == "login" and .status == "success" then $after.username else null end),
      $given.login_id,
      $given.email,
      $given.switch_request.email,
      .meta.client_id,
      .meta.user_id,
      .actor.user_id
    )],
    target: [first_of(
      $given.user.username,
      $given.bot.username,
      $before.username,
      $after.username,
      $before.name,
      $given.user_id,
      $given.id,
      (.error.description | strings | capture("user_id=(?<id>[a-z0-9]{26})").id)
    )],
    role: [first_of($after.roles, $given.roles)],
    code: .error.status_code
  }
| map_values(if type == "array" then .[] else . end)
| map_values(select(. != null and . != "") | tostring | .[:$limit])
