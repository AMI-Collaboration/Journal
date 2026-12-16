(define (problem make_living_room_cozy)
  (:domain robot2)
  (:objects
    robot2 - robot
    lightSwitch - object
    tv - object
  )
  (:init
    (at robot2 lightSwitch)
    (at robot2 tv)
    (inaction robot2)
  )
  (:goal
    (and
      (switch-on robot2 lightSwitch)
      (switch-on robot2 tv)
    )
  )
)