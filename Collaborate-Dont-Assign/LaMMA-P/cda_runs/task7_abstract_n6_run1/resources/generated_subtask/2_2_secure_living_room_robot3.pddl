(define (problem secure_living_room_robot3)
  (:domain robot3)
  (:objects
    robot3 - robot
    sofa - object
    chair - object
    livingRoom - object
  )
  (:init
    (at robot3 livingRoom)
    (at-location sofa livingRoom)
    (at-location chair livingRoom)
    (inaction robot3)
  )
  (:goal
    (and
      (object-close robot3 sofa)
      (object-close robot3 chair)
    )
  )
)